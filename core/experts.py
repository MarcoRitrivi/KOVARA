"""Client verso gli esperti (llama.cpp OpenAI-compatible) e verso Nomic.

 vincoli applicati:
- un solo modello generativo per host: la concorrenza per esperto è limitata
  dal ModelManager, non da questo client;
- Nomic (porte 8081) è usato SOLO per /health e /embedding: nessuna
  operazione di avvio/arresto/swap è implementata (e non va dichiarata tale).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import ExpertSpec
from .logging_setup import redact, redact_error

log = logging.getLogger("kovara.experts")


@dataclass
class CompletionResult:
    content: str
    reasoning: str | None
    model_served: str | None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    elapsed_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return self.content or self.reasoning or ""


@dataclass
class ImageGenerationResult:
    """Risposta di una generazione (sd-server di stable-diffusion.cpp).

    `images_b64` e' il base64 dichiarato dal server: le immagini restano in memoria
    il tempo di validarle e scriverle in `image_gen_dir`. Nel risultato del task va
    solo il descrittore (percorso, sha256, byte), non il base64.
    """

    images_b64: list[str] = field(default_factory=list)
    model_served: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class ExpertClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, user_agent: str = "kovara-core/0.1") -> None:
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=None,
            headers={"User-Agent": user_agent},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _headers(spec: ExpertSpec) -> dict[str, str]:
        return {}  # nessun segreto nel codice: eventuali chiavi vanno in env dedicato

    async def health(self, spec: ExpertSpec) -> dict[str, Any]:
        """Sondio di salute. llama-server/llama-swap rispondono su `/health`;
        sd-server (stable-diffusion.cpp) non espone `/health` e risponde su
        `/sdcpp/v1/models/status`: il secondo viene provato solo se il primo e'
        un 404/405, cosi' il comportamento degli esperti esistenti non cambia."""
        result = await self._probe(spec, "/health")
        if result["status_code"] in (404, 405):
            fallback = await self._probe(spec, "/sdcpp/v1/models/status")
            fallback["detail"] = (
                f"{result['detail']} (/health = {result['status_code']}); "
                f"usato /sdcpp/v1/models/status: {fallback['detail']}"
            )
            return fallback
        return result

    async def _probe(self, spec: ExpertSpec, path: str) -> dict[str, Any]:
        url = f"{spec.base_url.rstrip('/')}{path}"
        started = time.monotonic()
        try:
            response = await self._client.get(url, timeout=min(10.0, spec.timeout_s))
            ok = response.status_code == 200
            return {
                "ok": ok,
                "status_code": response.status_code,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "probe": path,
                "detail": response.text[:200] if not ok else "ok",
            }
        except Exception as exc:
            return {
                "ok": False,
                "status_code": None,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "probe": path,
                "detail": redact_error(exc),
            }

    async def models(self, spec: ExpertSpec) -> list[str]:
        """Modelli realmente serviti dal server. serve sempre e solo il
        modello caricato: questa è la fonte di verità, non la configurazione."""
        url = f"{spec.base_url.rstrip('/')}/v1/models"
        try:
            response = await self._client.get(url, timeout=min(15.0, spec.timeout_s))
            response.raise_for_status()
            payload = response.json()
        except Exception as exc:
            log.warning("models() fallita per %s: %s", spec.name, redact_error(exc))
            return []
        ids: list[str] = []
        for entry in payload.get("data", []) or []:
            if isinstance(entry, dict) and entry.get("id"):
                ids.append(str(entry["id"]))
            # llama-swap dichiara gli alias nel meta: sono gli id che il client puo'
            # usare (es. il nome del GGUF usato da Pi Agent e da KOVARA).
            meta = entry.get("meta") if isinstance(entry, dict) else None
            swap_meta = meta.get("llamaswap") if isinstance(meta, dict) else None
            if isinstance(swap_meta, dict):
                for alias in swap_meta.get("aliases") or []:
                    if alias and str(alias) not in ids:
                        ids.append(str(alias))
        for entry in payload.get("models", []) or []:
            value = entry.get("model") or entry.get("name") if isinstance(entry, dict) else entry
            if value and value not in ids:
                ids.append(str(value))
        return ids

    async def running(self, spec: ExpertSpec) -> list[dict[str, Any]] | None:
        """Modelli realmente caricati su un endpoint gestito da llama-swap.

        Ritorna None se l'endpoint non e' un gestore di swap (llama-server diretto
        risponde 404 su /running): in quel caso la fonte di verita' resta /v1/models.
        """
        url = f"{spec.base_url.rstrip('/')}/running"
        try:
            response = await self._client.get(url, timeout=min(15.0, spec.timeout_s))
            if response.status_code != 200:
                return None
            payload = response.json()
        except Exception as exc:
            log.debug("running() non disponibile per %s: %s", spec.name, redact_error(exc))
            return None
        if not isinstance(payload, dict) or "running" not in payload:
            return None
        return [entry for entry in payload.get("running") or [] if isinstance(entry, dict)]

    async def chat(
        self,
        spec: ExpertSpec,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        extra: dict[str, Any] | None = None,
    ) -> CompletionResult:
        url = f"{spec.base_url.rstrip('/')}/v1/chat/completions"
        body: dict[str, Any] = {
            "model": spec.model_id or "local",
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        if tools:
            body["tools"] = tools
        if extra:
            body.update(extra)

        started = time.monotonic()
        response = await self._client.post(
            url, json=body, headers=self._headers(spec), timeout=spec.timeout_s
        )
        elapsed = int((time.monotonic() - started) * 1000)
        if response.status_code >= 400:
            raise RuntimeError(
                f"esperto {spec.name}: HTTP {response.status_code} {redact(response.text[:300])}"
            )
        payload = response.json()
        choice = (payload.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        usage = payload.get("usage") or {}
        return CompletionResult(
            content=message.get("content") or "",
            reasoning=message.get("reasoning_content"),
            model_served=payload.get("model"),
            tool_calls=list(message.get("tool_calls") or []),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            elapsed_ms=elapsed,
            raw={"finish_reason": choice.get("finish_reason")},
        )

    async def txt2img(
        self,
        spec: ExpertSpec,
        *,
        prompt: str,
        negative: str | None = None,
        width: int = 512,
        height: int = 512,
        steps: int = 20,
        cfg_scale: float = 6.0,
        seed: int | None = None,
        batch_size: int = 1,
    ) -> ImageGenerationResult:
        """Genera immagini con sd-server (`POST /sdapi/v1/txt2img`).

        Campi inviati solo se sostenuti dall'endpoint, come da api.md di
        stable-diffusion.cpp: prompt, negative_prompt, width, height, steps,
        cfg_scale, seed, batch_size. Il modello realmente caricato NON e' nella
        risposta txt2img: viene letto subito dopo da `/v1/models`, perche' la
        verifica 'nessun modello fantasma' deve basarsi su cio' che il server
        dichiara, non sulla configurazione.
        """
        url = f"{spec.base_url.rstrip('/')}/sdapi/v1/txt2img"
        body: dict[str, Any] = {
            "prompt": prompt,
            "width": int(width),
            "height": int(height),
            "steps": int(steps),
            "cfg_scale": float(cfg_scale),
            "batch_size": int(batch_size),
        }
        if negative:
            body["negative_prompt"] = negative
        if seed is not None:
            body["seed"] = int(seed)

        started = time.monotonic()
        response = await self._client.post(
            url, json=body, headers=self._headers(spec), timeout=spec.timeout_s
        )
        elapsed = int((time.monotonic() - started) * 1000)
        if response.status_code >= 400:
            raise RuntimeError(
                f"esperto {spec.name}: HTTP {response.status_code} {redact(response.text[:300])}"
            )
        payload = response.json()
        declared_images = payload.get("images")
        if isinstance(declared_images, str):
            # Some servers return a bare base64 string instead of a list: normalizzato,
            # non iterato carattere per carattere.
            declared_images = [declared_images]
        images = [item for item in (declared_images or []) if isinstance(item, str)]
        served = payload.get("model")
        if not served:
            declared = await self.models(spec)
            served = declared[0] if declared else None
        return ImageGenerationResult(
            images_b64=images,
            model_served=served,
            params=payload.get("parameters") or {},
            elapsed_ms=elapsed,
            raw={"info": payload.get("info", ""), "images_richieste": body["batch_size"]},
        )

    async def embed(self, spec: ExpertSpec, texts: list[str]) -> list[list[float]]:
        """Usa il servizio Nomic esistente. Solo lettura: nessuna modifica."""
        url = f"{spec.base_url.rstrip('/')}/embedding"
        response = await self._client.post(url, json={"input": texts}, timeout=spec.timeout_s)
        response.raise_for_status()
        return extract_vectors(response.json())


def extract_vectors(payload: Any) -> list[list[float]]:
    """Normalizza le risposte /embedding di llama-server in una lista di vettori.

    Formati realmente osservati:
    - llama-embed (Nomic, 8081): `[{"index":0,"embedding":[[...]]}]`  (annidato)
    - altre build: `{"embedding":[[...]]}` oppure `{"data":[{"embedding":[...]}]}`
    """
    vectors: list[list[float]] = []

    def coerce(value: Any) -> None:
        if isinstance(value, dict):
            for key in ("embedding", "embeddings", "text_embedding", "data"):
                if key in value:
                    coerce(value[key])
                    return
            return
        if isinstance(value, list):
            if value and isinstance(value[0], (int, float)):
                vectors.append([float(item) for item in value])
                return
            for item in value:
                coerce(item)

    coerce(payload)
    return vectors
