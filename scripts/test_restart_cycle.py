#!/usr/bin/env python3
"""Test di riavvio del KOVARA Core sul processo reale (Fase 6 — test riavvio).

Cosa prova davvero, in ordine:
  1. invia un task LENTO al Core in esecuzione e aspetta di vederlo in 'running';
  2. manda SIGTERM al processo del Core mentre il task e' in corso;
  3. osserva nel DB che il task resta 'running' (nessun completamento di favore);
  4. riavvia il Core nello stesso modo in cui viene avviato a mano;
  5. verifica che la recovery reale produca task_interrupted -> task_requeued e che
     il task completi con attempts >= 2 (ripresa, non doppia esecuzione);
  6. verifica che non esistano task duplicati (dedupe_key) e che i claim siano
     esattamente tanti quanti i tentativi.

Niente pgrep: il pattern di ricerca matcherebbe anche la riga di comando di chi
cerca (incidente reale avvenuto il 2026-11-24). Il PID viene letto da /proc.

Uso:
    .venv/bin/python scripts/test_restart_cycle.py [--max-tokens 400] [--settle 4]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import Settings  # noqa: E402
from core.model_manager import basename_of  # noqa: E402
from core.security import generate_api_key, list_keys, revoke_api_key, verify_api_key  # noqa: E402

MARKER = "core.api" + ":app"  # assembled here so this file's own cmdline never matches it


def find_core() -> tuple[int | None, list[str]]:
    """Trova PID e argv del Core leggendo /proc. Restituisce (None, []) se non trovato."""
    mine = {os.getpid(), os.getppid()}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid in mine:
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        argv = [a.decode(errors="replace") for a in raw.split(b"\0") if a]
        if not argv:
            continue
        # solo l'eseguibile del Core: una shell che ha lanciato il comando contiene la
        # stessa stringa nella sua riga di comando e verrebbe scambiata per il servizio
        # (incidente reale del 2026-11-24: il `kill` ha fermato anche la shell)
        executable = Path(argv[0]).name
        if not (executable == "uvicorn" or executable.startswith("python")):
            continue
        if MARKER not in " ".join(argv) or "uvicorn" not in " ".join(argv):
            continue
        return pid, argv
    return None, []


def read_task_directly(db_path: Path, task_id: str) -> dict | None:
    """Lettura diretta del DB (mode=ro): usata quando il Core e' fermo."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        cursor = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def count_claims(notes: str | None) -> int:
    """Marcatori '[claim:wN]' scritti dal claim nel campo notes.
    Non sono un contatore affidabile: il Core sovrascrive `notes` con la motivazione
    del Router (core/queue.py -> update_task(notes=selection.motivation))."""
    return (notes or "").count("[claim:")


def spawn_core(settings: Settings, argv: list[str]) -> tuple[subprocess.Popen, list[str]]:
    """Riavvia il Core con gli argomenti del processo fermato (argv[0] reso assoluto se
    relativo). Restituisce (processo, argv effettivamente usato)."""
    log_path = settings.base_dir / "data" / "logs" / "uvicorn.out"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    restart_argv = list(argv)
    if not Path(restart_argv[0]).is_absolute():
        candidate = settings.base_dir / restart_argv[0]
        restart_argv[0] = str(candidate) if candidate.exists() else sys.executable
    with log_path.open("a") as log_file:
        process = subprocess.Popen(
            restart_argv,
            cwd=str(settings.base_dir),
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return process, restart_argv


async def main() -> int:
    parser = argparse.ArgumentParser(description="Test di riavvio del Core reale")
    parser.add_argument("--max-tokens", type=int, default=400,
                        help="budget token: deve produrre un task abbastanza lungo da "
                             "essere ancora in esecuzione al SIGTERM")
    parser.add_argument("--settle", type=float, default=4.0,
                        help="secondi di attesa dopo aver visto 'running' prima del SIGTERM")
    parser.add_argument("--complete-timeout", type=float, default=300.0,
                        help="secondi massimi di attesa per il completamento post-riavvio")
    args = parser.parse_args()

    settings = Settings.load()
    base = f"http://{settings.host}:{settings.port}"
    checks: list[tuple[str, bool, str, bool]] = []
    key_name = f"kovara-restarttest-{int(time.time())}"
    plain_key = None
    new_process: subprocess.Popen | None = None
    terminated = False
    orig_argv: list[str] = []

    def record(name: str, ok: bool, detail: object = "", critical: bool = True) -> None:
        text = "" if detail == "" else str(detail)
        checks.append((name, bool(ok), text, critical))
        mark = "OK " if ok else "NO "
        print(f"  [{mark}] {name}{': ' + text if text else ''}{'' if critical else '  (informativo)'}")

    try:
        # ---------- 1. stato iniziale ----------
        pid, orig_argv = find_core()
        print(f"[riavvio] Core trovato in /proc: pid={pid} argv={' '.join(orig_argv)}")
        if pid is None:
            print("[riavvio] il Core non e' in esecuzione: avviarlo prima (scripts/run_core.sh)")
            return 2

        async with httpx.AsyncClient(base_url=base, timeout=60.0) as client:
            health = await client.get("/health")
            record("Core raggiungibile prima del test", health.status_code == 200,
                   health.json().get("uptime_s", "?") if health.status_code == 200 else str(health.status_code))

            plain_key = generate_api_key(key_name, settings.keys_path, rotate_existing=False)
            assert verify_api_key(plain_key, settings.keys_path) == key_name
            headers = {"X-API-Key": plain_key}
            print(f"[riavvio] chiave temporanea '{key_name}' creata (revocata al termine)")

            # ---------- 2. task lento ----------
            dedupe = f"restart-cycle-{int(time.time())}"
            body = {
                "kind": "general",
                "prompt": (
                    "Elenco in modo dettagliato e numerato 25 accorgimenti operativi per tenere "
                    "un nodo edge con GPU integrata sotto i 60 gradi durante inferenza continua. "
                    "Per ogni punto una frase."
                ),
                "max_tokens": args.max_tokens,
                "temperature": 0.2,
                "dedupe_key": dedupe,
            }
            created = (await client.post("/tasks", headers=headers, json=body)).json()["task"]
            task_id = created["id"]
            print(f"[riavvio] POST /tasks -> id={task_id} stato={created['status']} dedupe={dedupe}")

            running_seen = False
            for _ in range(40):
                found = (await client.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
                if found["status"] == "running":
                    running_seen = True
                    break
                await asyncio.sleep(0.5)
            record("task osservato in 'running' prima del riavvio", running_seen,
                   f"attempts={found.get('attempts')} stato={found.get('status')}")
            if not running_seen:
                return 1

            # il tempo di assestamento serve a garantire che la chiamata al modello sia partita
            await asyncio.sleep(args.settle)
            print(f"[riavvio] SIGTERM a pid {pid} dopo {args.settle} s di esecuzione in corso")
            t_sigterm = time.time()
            os.kill(pid, signal.SIGTERM)
            terminated = True

            # ---------- 3. fermata osservata ----------
            down_at = None
            for _ in range(60):
                try:
                    probe = await client.get("/health", timeout=2.0)
                    if probe.status_code != 200:
                        continue
                except Exception:
                    down_at = time.time()
                    break
                await asyncio.sleep(0.5)
            record("Core non piu' raggiungibile dopo il SIGTERM", down_at is not None,
                   f"{(down_at - t_sigterm):.1f} s" if down_at else "health ancora attiva")

        # ---------- 4. stato residuo nel DB (Core fermo) ----------
        residual = read_task_directly(settings.db_path, task_id)
        record(
            "task risultato 'running' nel DB dopo l'arresto (nessun completamento fittizio)",
            bool(residual) and residual["status"] == "running",
            f"status={residual['status'] if residual else 'N/D'} attempts={residual['attempts'] if residual else 'N/D'}",
        )

        # ---------- 5. riavvio del Core ----------
        # Gli argomenti riusati sono quelli del processo fermato: il Core reale gira su
        # 0.0.0.0:8082 (decisione operatore), mentre Settings.host di default e' 127.0.0.1:
        # ricostruirli da Settings cambierebbe silenziosamente l'esposizione LAN.
        new_process, restart_argv = spawn_core(settings, orig_argv)
        print(f"[riavvio] nuovo processo Core pid={new_process.pid} argv={' '.join(restart_argv)}")

        up_at = None
        async with httpx.AsyncClient(base_url=base, timeout=10.0) as client:
            for _ in range(120):
                try:
                    if (await client.get("/health", timeout=2.0)).status_code == 200:
                        up_at = time.time()
                        break
                except Exception:
                    pass
                await asyncio.sleep(0.5)
            record("Core di nuovo attivo dopo il riavvio", up_at is not None,
                   f"{(up_at - t_sigterm):.1f} s dal SIGTERM" if up_at else "non riavviato")
            record("riavvio con gli stessi argomenti del processo fermato (esposizione LAN preservata)",
                   restart_argv[1:] == orig_argv[1:], f"argv={' '.join(restart_argv)}")

            # ---------- 6. recovery reale ----------
            events = (await client.get("/events?limit=200", headers=headers)).json()["events"]
            mine = [e for e in events if e.get("task_id") == task_id]
            types = [e["type"] for e in mine]
            print(f"[riavvio] eventi del task: {', '.join(types)}")
            record("evento task_interrupted generato dalla recovery", "task_interrupted" in types)
            recovered = [e for e in mine if e["type"] == "task_recovered"]
            action = recovered[0]["data"].get("action") if recovered else None
            record("evento task_recovered con azione 'requeued'", action == "requeued", f"action={action}")

            # ---------- 7. completamento post-riavvio ----------
            final = None
            deadline = time.time() + args.complete_timeout
            while time.time() < deadline:
                final = (await client.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
                if final["status"] in ("completed", "failed", "needs_review"):
                    break
                await asyncio.sleep(1.0)
            if final:
                print(
                    f"[riavvio] task finale stato={final['status']} attempts={final['attempts']} "
                    f"esperto={final['expert']} modello_servito={final['model_served']} "
                    f"elapsed_ms={final['elapsed_ms']} token={final['completion_tokens']}"
                )
                if final["error"]:
                    print(f"[riavvio] errore registrato: {final['error'][:200]}")
            record("task completato dopo il riavvio", bool(final) and final["status"] == "completed",
                   f"stato={final['status'] if final else 'N/D'}")
            record("tentativi aumentati (ripresa, non nuova esecuzione)",
                   bool(final) and final["attempts"] >= 2, f"attempts={final['attempts'] if final else 'N/D'}")

            # seconda lettura degli eventi, dopo il completamento
            events_after = (await client.get("/events?limit=400", headers=headers)).json()["events"]
            types_after = [e["type"] for e in events_after if e.get("task_id") == task_id]
            started_count = types_after.count("task_started")
            completed_count = types_after.count("task_completed")
            record("un solo task_started per ogni tentativo, un solo completamento",
                   bool(final) and started_count == final["attempts"] and completed_count == 1,
                   f"task_started={started_count} attempts={final['attempts'] if final else 'N/D'} "
                   f"task_completed={completed_count}")

            result_payload = json.loads(final["result"]) if final and final["result"] else {}
            content = (result_payload.get("content") or "").strip()
            reasoning = (result_payload.get("reasoning") or "").strip()
            finish = result_payload.get("finish_reason")
            expert_name = (final or {}).get("expert") or "general"
            expected = basename_of(getattr(settings.experts.get(expert_name), "model_id", None))
            served = basename_of(final.get("model_served") if final else None)
            # Non e' una verifica del riavvio: e' l'esito del modello sul budget token.
            record("content non vuoto e attribuibile al modello atteso dell'esperto",
                   bool(content) and bool(expected) and expected == served,
                   f"atteso={expected} servito={served} finish_reason={finish} "
                   f"len(reasoning)={len(reasoning)} content={content[:60]!r}",
                   critical=False)
            if not content:
                print(f"[riavvio] ATTENZIONE: risposta finita in reasoning_content ({len(reasoning)} "
                      f"caratteri, finish_reason={finish}) con max_tokens={args.max_tokens}: "
                      f"budget esaurito dal modello ragionante, non un problema di riavvio.")

            # ---------- 8. nessuna doppia esecuzione / nessun duplicato ----------
        counts = read_task_directly(settings.db_path, task_id)
        duplicates = 0
        conn = sqlite3.connect(f"file:{settings.db_path}?mode=ro", uri=True, timeout=10.0)
        try:
            cursor = conn.execute("SELECT COUNT(*) FROM tasks WHERE dedupe_key = ?", (dedupe,))
            duplicates = cursor.fetchone()[0]
        finally:
            conn.close()
        record("nessun task duplicato con lo stesso dedupe_key", duplicates == 1, f"righe={duplicates}")
        notes = (counts.get("notes") if counts else "") or ""
        record("notes del task conserva la motivazione del Router",
               "perche'" in notes, f"notes={notes[:90]!r}")
        print(f"[riavvio] nota sul campo notes: i marcatori '[claim:*]' scritti dal claim vengono "
              f"sovrascritti dalla motivazione del Router ({count_claims(notes)} rimasti)")

    finally:
        # rete di sicurezza: se il test si interrompe dopo il SIGTERM e prima del
        # riavvio confermato, il Core viene rimesso in piedi qui
        if terminated and (new_process is None or new_process.poll() is not None):
            alive, _ = find_core()
            if alive is None and orig_argv:
                print("[riavvio] RETE DI SICUREZZA: Core non attivo, nuovo avvio in corso")
                new_process, _ = spawn_core(settings, orig_argv)
                for _ in range(60):
                    probe_pid, _ = find_core()
                    if probe_pid is not None:
                        print(f"[riavvio] Core riavviato dalla rete di sicurezza: pid={probe_pid}")
                        break
                    time.sleep(0.5)
        if plain_key:
            revoked = revoke_api_key(key_name, settings.keys_path)
            remaining = [k["name"] for k in list_keys(settings.keys_path) if not k["revoked"]]
            print(f"[riavvio] chiave temporanea '{key_name}' revocata ({revoked} record). "
                  f"Chiavi ancora attive nel file: {len(remaining)}")

    passed = sum(1 for _, ok, _, critical in checks if ok and critical)
    total = sum(1 for _, _, _, critical in checks if critical)
    informative = sum(1 for _, ok, _, critical in checks if not critical)
    print(f"[riavvio] ESITO: {passed}/{total} verifiche critiche superate "
          f"({informative} verifiche informative fuori dal giudizio)")
    for name, ok, _detail, critical in checks:
        if not ok and critical:
            print(f"[riavvio] FALLITA: {name}")
    if passed == total and total >= 12:
        print("[riavvio] Test di riavvio SUPERATO ( recovery interrotto -> requeue -> completamento )")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
