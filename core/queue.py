"""Smart Queue persistente in asyncio (master plan §8).

Nessun Redis. Persistenza SQLite. Coda in memoria per l'ordine, stato reale nel DB.

Stati: queued, running, completed, failed, paused, cancelled, interrupted,
needs_review.

Riavvio: ogni task 'running' diventa 'interrupted'; se ha ancora tentativi
viene rimesso in coda, altrimenti passa a 'needs_review' (recupero senza
esecuzioni doppie accidentali).

Regola Jetson rispettata tramite il semaforo del ModelManager: un solo
modello generativo per host alla volta.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import logging
import time
import uuid
from typing import Any

from .config import Settings
from .db import Database, Task
from .events import EventBus
from .experts import CompletionResult, ExpertClient, ImageGenerationResult
from .images import multimodal_content, read_image_b64
from .logging_setup import redact_error
from .model_manager import ModelManager
from .router import NoExpertAvailable, Router, Selection
from .toolcall import parse_mini_cpm

log = logging.getLogger("kovara.queue")


class SmartQueue:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        bus: EventBus,
        router: Router,
        manager: ModelManager,
        client: ExpertClient,
    ) -> None:
        self.settings = settings
        self.db = db
        self.bus = bus
        self.router = router
        self.manager = manager
        self.client = client
        self._wake = asyncio.Event()
        self._workers: list[asyncio.Task] = []
        self._stopping = False

    # ---------------- produzione ----------------

    async def enqueue(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        priority: int = 5,
        requested_expert: str | None = None,
        dedupe_key: str | None = None,
    ) -> tuple[Task, bool]:
        """Restituisce (task, creato_ora). Se dedupe_key esiste già,
        restituisce il task esistente con creato_ora=False (no doppie esecuzioni)."""
        task = Task(
            id=str(uuid.uuid4()),
            kind=kind,
            payload=payload,
            priority=priority,
            requested_expert=requested_expert,
            dedupe_key=dedupe_key,
        )
        created = await self.db.create_task(task)
        if created is None:
            existing = await self._find_by_dedupe(dedupe_key)
            await self.bus.publish(
                "task_queued", task.id, status="duplicate", dedupe_key=dedupe_key,
                existing_task_id=existing.id if existing else None,
            )
            return (existing or task), False
        await self.bus.publish("task_created", task.id, kind=kind, priority=priority)
        await self.bus.publish("task_queued", task.id, status="queued")
        self._wake.set()
        return task, True

    async def _find_by_dedupe(self, dedupe_key: str | None) -> Task | None:
        if not dedupe_key:
            return None
        cursor = await self.db.conn.execute("SELECT * FROM tasks WHERE dedupe_key = ?", (dedupe_key,))
        row = await cursor.fetchone()
        await cursor.close()
        return Task.from_row(row) if row else None

    # ---------------- ciclo di vita ----------------

    async def start(self) -> int:
        recovered = await self.recover()
        for index in range(self.settings.worker_count):
            self._workers.append(asyncio.create_task(self._worker(f"w{index}")))
        return recovered

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        for worker in self._workers:
            worker.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()

    async def recover(self) -> int:
        """Distinzione dopo riavvio: completati / in attesa / interrotti /
        da riprendere / da verificare."""
        await self.bus.publish("recovery_started", None)
        interrupted = await self.db.mark_interrupted()
        resumed = 0
        for task_id in interrupted:
            task = await self.db.get_task(task_id)
            if task is None:
                continue
            await self.bus.publish("task_interrupted", task_id, attempts=task.attempts)
            if task.attempts < self.settings.max_attempts:
                await self.db.update_task(task_id, status="queued")
                await self.bus.publish("task_recovered", task_id, action="requeued")
                resumed += 1
            else:
                await self.db.update_task(
                    task_id, status="needs_review", error="interrotto, tentativi esauriti"
                )
                await self.bus.publish("task_recovered", task_id, action="needs_review")
        counts = await self.db.queue_counts()
        await self.bus.publish("recovery_completed", None, counts=counts, resumed=resumed)
        self._wake.set()
        return resumed

    async def pause(self, task_id: str) -> Task | None:
        task = await self.db.get_task(task_id)
        if task is None or task.status not in ("queued",):
            return None
        await self.db.update_task(task_id, status="paused")
        await self.bus.publish("task_paused", task_id)
        return await self.db.get_task(task_id)

    async def resume(self, task_id: str) -> Task | None:
        task = await self.db.get_task(task_id)
        if task is None or task.status not in ("paused", "needs_review", "interrupted"):
            return None
        await self.db.update_task(task_id, status="queued")
        await self.bus.publish("task_queued", task_id, status="resumed")
        self._wake.set()
        return await self.db.get_task(task_id)

    async def cancel(self, task_id: str) -> Task | None:
        task = await self.db.get_task(task_id)
        if task is None or task.status in ("completed", "cancelled"):
            return None
        await self.db.update_task(task_id, status="cancelled", finished_at=time.time())
        await self.bus.publish("task_cancelled", task_id, was=task.status)
        return await self.db.get_task(task_id)

    # ---------------- esecuzione ----------------

    async def _worker(self, worker_id: str) -> None:
        while not self._stopping:
            task = await self.db.claim_next_task(worker_id)
            if task is None:
                self._wake.clear()
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=self.settings.queue_wake_timeout_s)
                except asyncio.TimeoutError:
                    continue
                continue
            await self._run_task(task)

    async def _run_task(self, task: Task) -> None:
        await self.bus.publish("task_started", task.id, expert=task.requested_expert,
                               attempt=task.attempts)
        selection: Selection | None = None
        reserved = False
        try:
            selection = await self.router.select(
                task.kind, task.requested_expert,
                requires_image=bool(task.payload.get("image")),
            )
            reserved = True
            task.expert = selection.expert
            await self.db.update_task(task.id, expert=selection.expert, notes=selection.motivation)
            if self.settings.experts[selection.expert].role == "image":
                # Percorso separato: txt2img non e' una chat e la risposta non e'
                # testo. Il rilascio del semaforo avviene comunque nel `finally`.
                await self._run_image_task(task, selection)
                return
            result = await self._call_expert(selection, task)
        except NoExpertAvailable as exc:
            if getattr(exc, "capacity_contention", False):
                await self._requeue_for_capacity(task, exc)
                return
            await self._handle_failure(task, exc)
            return
        except Exception as exc:
            await self._handle_failure(task, exc)
            return
        finally:
            if reserved and selection is not None:
                self.manager.release(selection.expert)

        served_ok = self._model_matches(task.expert, result.model_served)
        if not served_ok:
            await self._handle_failure(
                task,
                RuntimeError(
                    f"model_mismatch: richiesto {task.expert}, servito {result.model_served}"
                ),
            )
            return

        # Il server llama.cpp recente restituisce tool_calls gia' strutturati (formato
        # OpenAI): quelli hanno priorita'. Il parsing XML (MiniCPM in testo libero) resta
        # come fallback per i modelli che emettono gli strumenti nel contenuto.
        structured = [c for c in result.tool_calls if isinstance(c, dict)]
        text_calls = [c.to_openai() for c in parse_mini_cpm(result.text)]
        tool_calls = structured or text_calls
        finish = result.raw.get("finish_reason")
        # Budget esaurito nel reasoning: il modello ha prodotto testo ma tutto in
        # reasoning_content, quindi `content` e' vuoto. Misurato 2026-11-24 con
        # MiniCPM5-2B (400 token: content 0, reasoning 1566 caratteri; 700 token:
        # content 0, reasoning 3177) e con LFM2.5-8B. Viene dichiarato, non nascosto:
        # un task 'completed' con content vuoto non e' un successo.
        degraded: str | None = None
        if not (result.content or "").strip() and (result.reasoning or "").strip():
            degraded = "content_vuoto_budget_esaurito" if finish == "length" else "content_vuoto"
        payload_out = {
            "expert": task.expert,
            "model_served": result.model_served,
            "content": result.content,
            "reasoning": result.reasoning,
            "tool_calls": tool_calls,
            "tool_calls_source": "server" if structured else ("text" if text_calls else None),
            "finish_reason": finish,
            "degraded": degraded,
        }
        await self.db.update_task(
            task.id,
            status="completed",
            finished_at=time.time(),
            model_served=result.model_served,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            elapsed_ms=result.elapsed_ms,
            error=None,
            result=json.dumps(payload_out, ensure_ascii=False),
        )
        await self.bus.publish(
            "task_completed", task.id, expert=task.expert, tokens=result.completion_tokens,
            elapsed_ms=result.elapsed_ms, tool_calls=len(tool_calls),
        )
        if degraded:
            await self.bus.publish(
                "task_completed_degraded", task.id, expert=task.expert,
                degraded=degraded, finish_reason=finish,
                chars_reasoning=len(result.reasoning or ""),
                completion_tokens=result.completion_tokens,
            )

    # ---------------- generazione immagini (esperto role='image') ----------------

    async def _run_image_task(self, task: Task, selection: Selection) -> None:
        """Task text-to-image: niente chat, la risposta e' un PNG in base64.

        Regole applicate:
        - il modello dichiarato dal server viene verificato PRIMA di salvare;
        - i byte vengono validati (magic PNG) e scritti solo in `image_gen_dir`;
        - nessuna sovrascrittura: se il nome esiste, il file prende un suffisso;
        - nel risultato del task vanno percorso, sha256 e dimensione, non il base64;
        - zero immagini ricevute e' dichiarato (`degraded`), non e' un successo.
        """
        spec = self.settings.experts[selection.expert]
        payload = task.payload
        params = {
            "width": int(payload.get("width") or self.settings.image_gen_default_width),
            "height": int(payload.get("height") or self.settings.image_gen_default_height),
            "steps": int(payload.get("steps") or self.settings.image_gen_default_steps),
            "cfg_scale": float(payload.get("cfg_scale") or self.settings.image_gen_default_cfg),
            "count": max(1, int(payload.get("count") or 1)),
            "seed": payload.get("seed"),
            "negative_prompt": payload.get("negative_prompt"),
        }
        try:
            result = await self.client.txt2img(
                spec,
                prompt=str(payload.get("prompt") or ""),
                negative=params["negative_prompt"],
                width=params["width"],
                height=params["height"],
                steps=params["steps"],
                cfg_scale=params["cfg_scale"],
                seed=params["seed"],
                batch_size=params["count"],
            )
        except Exception as exc:
            await self._handle_failure(task, exc)
            return

        if not self._model_matches(task.expert, result.model_served):
            await self._handle_failure(
                task,
                RuntimeError(
                    f"model_mismatch: richiesto {task.expert}, servito {result.model_served}"
                ),
            )
            return

        try:
            images = self._store_generated_images(task.id, result.images_b64)
        except Exception as exc:
            await self._handle_failure(task, exc)
            return

        degraded = None if images else "nessuna_immagine_ricevuta"
        payload_out = {
            "expert": task.expert,
            "model_served": result.model_served,
            "content": "",
            "images": images,
            "generation": {**params, "server_params": result.params},
            "finish_reason": None,
            "degraded": degraded,
        }
        await self.db.update_task(
            task.id,
            status="completed",
            finished_at=time.time(),
            model_served=result.model_served,
            elapsed_ms=result.elapsed_ms,
            error=None,
            result=json.dumps(payload_out, ensure_ascii=False),
        )
        await self.bus.publish(
            "task_completed", task.id, expert=task.expert,
            elapsed_ms=result.elapsed_ms, images=len(images),
        )
        if degraded:
            await self.bus.publish(
                "task_completed_degraded", task.id, expert=task.expert,
                degraded=degraded, images=0,
            )

    def _store_generated_images(self, task_id: str, images_b64: list[str]) -> list[dict[str, Any]]:
        """Decodifica, valida e scrive i PNG generati. Ritorna i descrittori."""
        out_dir = self.settings.image_gen_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        limit = self.settings.image_gen_max_mb * 1024 * 1024
        stored: list[dict[str, Any]] = []
        for index, item in enumerate(images_b64):
            try:
                raw = base64.b64decode(item, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise RuntimeError(f"immagine {index}: base64 non valido: {redact_error(exc)}")
            if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                raise RuntimeError(
                    f"immagine {index}: formato non PNG (magic {raw[:8]!r})"
                )
            if len(raw) > limit:
                raise RuntimeError(
                    f"immagine {index}: {len(raw)} byte oltre il limite dichiarato "
                    f"{limit} byte"
                )
            name = f"{task_id[:8]}-{index}.png"
            path = out_dir / name
            if path.exists():
                path = out_dir / f"{task_id[:8]}-{index}-{int(time.time())}.png"
            path.write_bytes(raw)
            path.chmod(0o640)
            stored.append({
                "path": str(path.relative_to(self.settings.base_dir)),
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "format": "png",
            })
        return stored

    async def _call_expert(self, selection: Selection, task: Task) -> CompletionResult:
        spec = self.settings.experts[selection.expert]
        messages = self._messages(task.payload)
        tools = task.payload.get("tools") or None
        max_tokens = int(task.payload.get("max_tokens", 1024))
        temperature = float(task.payload.get("temperature", 0.2))
        return await self.client.chat(
            spec, messages, tools=tools, max_tokens=max_tokens, temperature=temperature
        )

    def _messages(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Costruisce i messaggi per l'esperto.

        Se il payload contiene `image` (Vision/OCR) il messaggio utente diventa
        multimodale: testo + image_url con data URL base64. L'immagine viene letta
        QUI, all'esecuzione: in coda resta solo il percorso.
        """
        messages: list[dict[str, Any]] = []
        system = payload.get("system")
        if system:
            messages.append({"role": "system", "content": str(system)})
        prompt = str(payload.get("prompt") or payload.get("input") or "")
        history = payload.get("history") or []
        for item in history:
            if isinstance(item, dict) and item.get("role") in ("user", "assistant"):
                messages.append({"role": item["role"], "content": str(item.get("content", ""))})

        image = payload.get("image")
        if isinstance(image, dict) and image:
            b64, mime = read_image_b64(image, max_bytes=self.settings.image_max_mb * 1024 * 1024)
            messages.append({"role": "user", "content": multimodal_content(prompt, b64, mime)})
        else:
            messages.append({"role": "user", "content": prompt})
        return messages

    def _model_matches(self, expert: str, served: str | None) -> bool:
        spec = self.settings.experts.get(expert)
        if spec is None or not spec.model_id:
            return True
        from .model_manager import basename_of

        return basename_of(spec.model_id) == basename_of(served)

    async def _requeue_for_capacity(self, task: Task, exc: NoExpertAvailable) -> None:
        """Contesa di capacita': l'esperto c'e' ma e' occupato (max_concurrency = 1, un solo
        modello generativo per host).

        Il task viene rimesso in coda SENZA consumare tentativi. Prima di questa correzione,
        sotto carico normale 2 task su 4 finivano 'failed' dopo ~5 s di attesa perche' il
        semaforo esaurito consumava i 3 tentativi disponibili (misurato il 2026-11-25 con
        scripts/load_test_core.py: 'NoExpertAvailable: ... general: esperto occupato').
        L'attesa complessiva e' limitata da capacity_wait_max_s: oltre quel limite il task
        fallisce con un motivo dichiarato, non resta in coda per sempre.
        """
        message = redact_error(exc)
        waited = time.time() - (task.created_at or time.time())
        if waited > self.settings.capacity_wait_max_s:
            await self.db.update_task(
                task.id, status="failed", finished_at=time.time(),
                error=f"attesa di capacita' esaurita dopo {round(waited)} s: {message}",
            )
            await self.bus.publish(
                "task_failed", task.id, attempt=task.attempts, reason=message,
                action="stop", waited_s=round(waited, 1),
            )
            log.error("task %s fallito: attesa di capacita' oltre %s s", task.id,
                      self.settings.capacity_wait_max_s)
            return
        kept = max(0, task.attempts - 1)  # si annulla l'incremento del claim
        await self.db.update_task(
            task.id, status="queued", attempts=kept, error=None, started_at=None, finished_at=None
        )
        task.status = "queued"
        task.attempts = kept
        await self.bus.publish(
            "task_waiting_capacity", task.id, expert=task.expert, waited_s=round(waited, 1),
            attempts_kept=kept, reason=message,
        )
        log.info("task %s rimesso in coda per capacita' (attesi %.1f s)", task.id, waited)
        await asyncio.sleep(self.settings.capacity_retry_delay_s)
        self._wake.set()

    async def _handle_failure(self, task: Task, exc: Exception) -> None:
        message = redact_error(exc)
        log.error("task %s fallito: %s", task.id, message)
        if task.attempts < self.settings.max_attempts:
            await self.db.update_task(
                task.id, status="queued", error=message, finished_at=None
            )
            await self.bus.publish(
                "task_failed", task.id, attempt=task.attempts, reason=message, action="requeued"
            )
            self._wake.set()
        else:
            await self.db.update_task(
                task.id, status="failed", error=message, finished_at=time.time()
            )
            await self.bus.publish(
                "task_failed", task.id, attempt=task.attempts, reason=message, action="stop"
            )

    async def stats(self) -> dict[str, Any]:
        counts = await self.db.queue_counts()
        return {
            "counts": counts,
            "workers": len(self._workers),
            "max_attempts": self.settings.max_attempts,
            "in_flight": self.manager._in_flight,
        }
