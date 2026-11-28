#!/usr/bin/env python3
"""Prepara il test di riavvio della macchina (criterio 14, master plan §25 Fase 6).

Cosa fa davvero:
  1. invia N task LENTI al Core in esecuzione (code + general) cosi che, al momento del
     `sudo reboot`, uno sia in `running` e gli altri in `queued`;
  2. aspetta di vedere almeno un task in `running` (senza di questo il test non prova nulla);
  3. scrive il marker `data/reboot_test.json` con boot_id, PID del servizio e stato dei task
    prima del riavvio;
  4. stampa il comando esatto da eseguire e il comando di verifica post-boot.

Non riavvia niente: `sudo reboot` resta un'azione dell'operatore (e terminate la sessione Pi
in corso: la verifica si fa in una nuova sessione).

Nota chiave API: la chiave di sessione viene letta dal file 0600 e usata solo in memoria,
**mai stampata** (regola dell'operatore sui file .key).

Uso:
    .venv/bin/python scripts/prepare_reboot_test.py
    .venv/bin/python scripts/prepare_reboot_test.py --tasks 6 --max-tokens 2000
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import Settings  # noqa: E402

MARKER = ROOT / "data" / "reboot_test.json"
SERVICE = "kovara-core.service"


def read_session_key(settings: Settings) -> str:
    """Legge data/kovara-session.key (0600) senza mai mostrare il contenuto."""
    path = settings.base_dir / "data" / "kovara-session.key"
    if not path.exists():
        raise SystemExit(
            "nessuna chiave di sessione: scripts/pi_session_key.py create --hours 24"
        )
    if path.stat().st_mode & 0o077:
        raise SystemExit(f"{path} ha permessi troppo larghi (attesi 0600)")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise SystemExit(f"{path} vuoto")
    return value


def boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()


def service_state() -> dict[str, str]:
    out = subprocess.run(
        ["systemctl", "show", SERVICE, "-p", "ActiveState", "-p", "UnitFileState", "-p", "ExecMainPID"],
        capture_output=True,
        text=True,
    ).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


PROMPTS = [
    ("general", "Elenco e spiega 25 punti su cosa deve controllare un operatore prima di "
                "riavviare un nodo che serve modelli linguistici in LAN. Un punto per riga, "
                "numerato, senza introduzione e senza conclusione."),
    ("code", "Scrivi una checklist dettagliata (30 voci) per verificare che un servizio systemd "
             "che espone API HTTPS sia tornato sano dopo un riavvio. Solo voci numerate."),
    ("general", "Descrivi in 25 punti distinti cosa puo' andare storto quando un task in corso "
                "viene interrotto da uno spegnimento improvviso e come un coda lo riprende. "
                "Punti numerati."),
    ("code", "Elenca 25 controlli reali (con comando) su un database SQLite usato da una coda di "
             "task dopo un crash. Solo voci numerate."),
    ("general", "Elenca 25 differenze tra riavvio di un processo e riavvio della macchina per un "
                "nodo con servizi systemd e modelli su un secondo host. Punti numerati."),
    ("code", "Scrivi 25 righe di verifica per una dashboard servita in HTTPS con sessioni JWT. "
             "Solo voci numerate."),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="prepara il test di riavvio macchina")
    parser.add_argument("--tasks", type=int, default=4, help="task da inviare (max 6)")
    parser.add_argument("--max-tokens", type=int, default=1800)
    parser.add_argument("--running-timeout", type=float, default=180.0,
                        help="secondi massimi per aspettare un task in running")
    parser.add_argument("--window", type=float, default=90.0,
                        help="secondi di finestra finale in cui il riavvio deve avvenire")
    args = parser.parse_args()

    settings = Settings.load()
    base, verify = settings.client_targets()[0]
    key = read_session_key(settings)
    client = httpx.Client(base_url=base, verify=verify, headers={"X-API-Key": key}, timeout=30.0)

    health = client.get("/health")
    print(f"[pre] GET {base}/health -> {health.status_code} uptime {health.json().get('uptime_s')}s")
    state = service_state()
    print(f"[pre] {SERVICE}: ActiveState={state.get('ActiveState')} UnitFileState={state.get('UnitFileState')} "
          f"ExecMainPID={state.get('ExecMainPID')}")
    if state.get("ActiveState") != "active":
        print("[pre] ATTENZIONE: il servizio non e' active, il test non e' valido")
        return 1

    tasks: list[dict] = []
    for index in range(min(args.tasks, len(PROMPTS))):
        kind, prompt = PROMPTS[index]
        response = client.post(
            "/tasks",
            json={
                "kind": kind,
                "prompt": prompt,
                "max_tokens": args.max_tokens,
                "priority": 9 - index,
            },
        )
        payload = response.json()
        task = payload.get("task") or {}
        if not task.get("id"):
            print(f"[pre] creazione task fallita ({response.status_code}): {payload}")
            return 1
        tasks.append({"id": task["id"], "kind": kind, "priority": 9 - index})
        print(f"[pre] task {index + 1}/{min(args.tasks, len(PROMPTS))} {task['id'][:8]} kind={kind} "
              f"priority={9 - index} stato={task.get('status')}")

    # Deve risultare almeno un task in running: senza questo il riavvio non intercetta nulla
    running_seen = None
    deadline = time.monotonic() + args.running_timeout
    while time.monotonic() < deadline:
        time.sleep(3)
        statuses = {}
        for item in tasks:
            got = client.get(f"/tasks/{item['id']}").json().get("task") or {}
            statuses[item["id"]] = got.get("status")
            item["status_pre"] = got.get("status")
            item["attempts_pre"] = got.get("attempts")
        running = [i for i, s in statuses.items() if s == "running"]
        queued = [i for i, s in statuses.items() if s in ("queued", "waiting_capacity")]
        if running:
            running_seen = running[0]
            print(f"[pre] stato al momento: running={len(running)} queued/waiting={len(queued)}")
            break
        print(f"[pre] in attesa di un task in running (ora: {sorted(set(statuses.values()))})")

    if not running_seen:
        print("[pre] NESSUN task in running: il riavvio non proverebbe la ripresa. Riprova "
              "con --max-tokens piu' alto o --tasks piu' alto.")
        return 1

    # Finestra di riavvio: il marker viene SCRITTO SUBITO (altrimenti un riavvio durante la
    # finestra non lascerebbe nulla da verificare) e poi AGGIORNATO a ogni giro con lo stato
    # live dei task. Caso reale del 2026-11-25: marker 19:41, task conclusi 19:44, riavvio
    # 20:54 -> nessuna ripresa da dimostrare.
    terminal = {"completed", "failed", "cancelled", "needs_review"}

    def db_counts() -> tuple[int, int]:
        conn = sqlite3.connect(settings.db_path)
        try:
            tasks_now = conn.execute("select count(*) from tasks").fetchone()[0]
            events_now = conn.execute("select count(*) from events").fetchone()[0]
        finally:
            conn.close()
        return tasks_now, events_now

    def refresh_tasks() -> list[str]:
        for item in tasks:
            got = client.get(f"/tasks/{item['id']}").json().get("task") or {}
            item["status_pre"] = got.get("status", item.get("status_pre"))
            item["attempts_pre"] = got.get("attempts", item.get("attempts_pre"))
        return [i["id"] for i in tasks if i["status_pre"] not in terminal]

    open_ids = refresh_tasks()
    base_tasks, base_events = db_counts()
    prepared_at = time.time()
    marker = {
        "prepared_at": prepared_at,
        "prepared_at_human": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(prepared_at)),
        "boot_id_before": boot_id(),
        "service_before": state,
        "base_url": base,
        "tasks": tasks,
        "db_tasks_before": base_tasks,
        "db_tasks_before_includes_marker_tasks": True,
        "db_events_before": base_events,
        "open_task_ids_at_marker": open_ids,
        "reboot_window_s": args.window,
        "reboot_deadline_human": time.strftime(
            "%H:%M:%S", time.localtime(prepared_at + args.window)),
        "window_expired_without_reboot": False,
        "note": "test criterio 14: riavvio della macchina con task in corso",
    }

    def write_marker(extra: dict | None = None) -> None:
        data = dict(marker)
        data["open_task_ids_at_marker"] = open_ids
        data["tasks"] = tasks
        if extra:
            data.update(extra)
        MARKER.write_text(json.dumps(data, indent=2), encoding="utf-8")

    write_marker()
    print()
    print(f"[pre] marker scritto e mantenuto aggiornato: {MARKER}")
    print(f"[pre] DB al momento del marker: {base_tasks} task, {base_events} eventi")
    print(f"[pre] task in running: {running_seen[:8]}; ancora aperti: {len(open_ids)}/{len(tasks)}")
    print()
    print("[pre] ORA ESEGUI (azione dell'operatore, termina la sessione Pi):")
    print("[pre]     sudo reboot")
    print(f"[pre] Riavvia ENTRO le {args.window:.0f} s (entro {marker['reboot_deadline_human']}): "
          "oltre quel limite i task risultano conclusi e la verifica dichiara il test NON VALIDO.")
    print()

    window_end = time.monotonic() + args.window
    while time.monotonic() < window_end:
        time.sleep(5)
        open_ids = refresh_tasks()
        write_marker({"snapshot_at": time.time(),
                      "snapshot_at_human": time.strftime("%H:%M:%S")})
        left = int(window_end - time.monotonic())
        print(f"[pre] riavvio entro ~{left:3d} s: aperti={len(open_ids)}/{len(tasks)} "
              f"({', '.join(sorted(i['status_pre'] for i in tasks))})", flush=True)
        if not open_ids:
            break

    open_ids = refresh_tasks()
    if not open_ids:
        write_marker({"window_expired_without_reboot": True,
                      "note": "test NON VALIDO: task conclusi prima del riavvio"})
        print("[pre] TUTTI i task del marker sono terminati: senza un riavvio a task in corso "
              "la ripresa non e' dimostrabile. Riesegui prepare e riavvia subito.")
        return 1

    write_marker({"window_expired_without_reboot": True})
    print()
    print(f"[pre] finestra scaduta SENZA riavvio ({marker['reboot_deadline_human']}): "
          f"{len(open_ids)} task erano ancora aperti, ma il marker e' obsoleto. Riesegui:")
    print("[pre]     .venv/bin/python scripts/prepare_reboot_test.py && sudo reboot")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
