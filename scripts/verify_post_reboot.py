#!/usr/bin/env python3
"""Verifica la ripresa reale del KOVARA Core dopo un riavvio della macchina (criterio 14).

Esegue controlli reali e dichiara PASS/FALLITA uno per uno; non presume niente:

  1. `boot_id` diverso da quello del marker  -> la macchina ha davvero riavviato;
  2. `kovara-core.service` active + enabled   -> il servizio parte da solo al boot;
  3. PID del servizio diverso da prima        -> processo nuovo, non lo stesso di prima;
  4. `GET /health` in https col CA locale e uptime piccolo -> Core fresco e raggiungibile;
  5. eventi `recovery_started`, `task_interrupted`, `task_recovered` presenti dopo il marker
     -> la coda ha riconosciuto i task interrotti e li ha ripresi (non eseguiti due volte);
  6. i task del marker risultano terminali (completed/failed/needs_review) con attempts >= 2
     per quelli interrotti, e nessun task duplicato nel DB;
  7. esperti di nuovo healthy in `/experts` e memoria consultabile (`/memory/stats`).

Limiti dichiarati: il Core puo' aver terminato da piu' di `--max-uptime` secondi quando la
verifica viene lanciata (in quel caso l'uptime non e' una prova: la verifica lo dichiara come
`informativo`, non come fallimento).

Uso:
    .venv/bin/python scripts/verify_post_reboot.py
    .venv/bin/python scripts/verify_post_reboot.py --wait 300
"""

from __future__ import annotations

import argparse
import datetime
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

passed = 0
failed = 0
informational = 0


def check(label: str, ok: bool, detail: str) -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  OK   {label}: {detail}")
    else:
        failed += 1
        print(f"  FALLITA {label}: {detail}")


def check_na(label: str, detail: str) -> None:
    """Verita' non dimostrabile in questa esecuzione: dichiarata, non conteggiata come fallimento."""
    global informational
    informational += 1
    print(f"  N/A  {label}: {detail}")


def fmt_ts(ts: float | None) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%d %H:%M:%S") if ts else "-"


def read_session_key(settings: Settings) -> str:
    path = settings.base_dir / "data" / "kovara-session.key"
    if not path.exists():
        raise SystemExit("nessuna chiave di sessione: scripts/pi_session_key.py create --hours 24")
    if path.stat().st_mode & 0o077:
        raise SystemExit(f"{path} ha permessi troppo larghi (attesi 0600)")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise SystemExit(f"{path} vuoto")
    return value


def boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()


def machine_boot_time() -> float:
    """Epoch del boot corrente (/proc/stat btime): riferimento temporale reale."""
    for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
        parts = line.replace(":", " ").split()
        if parts and parts[0] == "btime" and len(parts) > 1:
            return float(parts[1])
    raise SystemExit("btime non trovato in /proc/stat")


def service_state() -> dict[str, str]:
    out = subprocess.run(
        ["systemctl", "show", SERVICE, "-p", "ActiveState", "-p", "UnitFileState", "-p", "ExecMainPID"],
        capture_output=True,
        text=True,
    ).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def main() -> int:
    parser = argparse.ArgumentParser(description="verifica la ripresa dopo riavvio macchina")
    parser.add_argument("--wait", type=float, default=240.0,
                        help="secondi massimi di attesa per i task terminali")
    parser.add_argument("--max-uptime", type=float, default=1800.0,
                        help="uptime massimo per considerare 'Core fresco' una prova")
    parser.add_argument("--keep-marker", action="store_true",
                        help="non cancellare data/reboot_test.json dopo la verifica")
    parser.add_argument("--ignore-invalid", action="store_true",
                        help="valuta comunque le verifiche di recovery anche se il riavvio "
                             "non ha intercettato task in corso (risultato NON valido)")
    args = parser.parse_args()

    if not MARKER.exists():
        print(f"marker assente: {MARKER} (esegui prima scripts/prepare_reboot_test.py)")
        return 1
    marker = json.loads(MARKER.read_text(encoding="utf-8"))

    settings = Settings.load()
    base, verify = settings.client_targets()[0]
    client = httpx.Client(
        base_url=base, verify=verify, headers={"X-API-Key": read_session_key(settings)}, timeout=30.0
    )

    print(f"=== ripresa dopo riavvio (marker del {marker.get('prepared_at_human')}) ===")
    open_marker = marker.get("open_task_ids_at_marker")
    if open_marker is not None:
        print(f"  marker: {len(open_marker)} task aperti all'ultimo snapshot, finestra "
              f"{marker.get('reboot_window_s')} s fino a {marker.get('reboot_deadline_human')}, "
              f"finestra_scaduta_senza_riavvio={marker.get('window_expired_without_reboot')}")

    # 1. la macchina ha davvero riavviato
    now_boot = boot_id()
    check(
        "boot_id cambiato",
        now_boot != marker["boot_id_before"],
        f"prima {marker['boot_id_before'][:8]}… ora {now_boot[:8]}…",
    )

    # 2/3. servizio attivo al boot e processo nuovo
    state = service_state()
    check(
        "servizio attivo e abilitato",
        state.get("ActiveState") == "active" and state.get("UnitFileState") == "enabled",
        f"ActiveState={state.get('ActiveState')} UnitFileState={state.get('UnitFileState')}",
    )
    pid_before = (marker.get("service_before") or {}).get("ExecMainPID")
    check(
        "PID del servizio cambiato",
        bool(state.get("ExecMainPID")) and state.get("ExecMainPID") != pid_before,
        f"prima {pid_before} ora {state.get('ExecMainPID')}",
    )

    # 4. trasporto cifrato e Core fresco
    health = client.get("/health")
    uptime = float((health.json() or {}).get("uptime_s") or 0)
    check("health https", health.status_code == 200, f"{base}/health -> {health.status_code}")
    fresh = uptime <= args.max_uptime
    check(
        "Core fresco (uptime)",
        fresh,
        (f"uptime {uptime:.0f} s (limite {args.max_uptime:.0f} s)" if fresh
         else f"uptime {uptime:.0f} s > {args.max_uptime:.0f} s: non e' prova di ripartenza, "
              "esegui la verifica subito dopo il boot"),
    )

    # 5. validita' del test: il riavvio deve aver intercettato un task davvero in corso
    db = sqlite3.connect(settings.db_path)
    db.row_factory = sqlite3.Row
    since = marker["prepared_at"]
    ids = [t["id"] for t in marker["tasks"]]
    placeholders = ",".join("?" * len(ids))
    timeline = db.execute(
        f"select id, status, attempts, started_at, finished_at from tasks where id in ({placeholders})",
        ids,
    ).fetchall()
    boot_time = machine_boot_time()
    terminal_states = {"completed", "failed", "cancelled", "needs_review"}

    interrupted_ids = [
        row["id"] for row in timeline
        if ((row["finished_at"] or 0) >= boot_time
            and (row["started_at"] or 0) >= boot_time)
        or row["status"] in ("interrupted", "needs_review")
    ]
    print(f"  riferimento: marker {fmt_ts(marker['prepared_at'])}, boot macchina {fmt_ts(boot_time)}")
    for row in timeline:
        pre = next((t.get("status_pre") for t in marker["tasks"] if t["id"] == row["id"]), "?")
        print(f"  task {row['id'][:8]} pre={pre} stato={row['status']} attempts={row['attempts']} "
              f"started={fmt_ts(row['started_at'])} finished={fmt_ts(row['finished_at'])}")

    test_valid = len(interrupted_ids) > 0
    if test_valid:
        check("il riavvio ha intercettato task in corso",
              True,
              f"{len(interrupted_ids)}/{len(ids)} task del marker conclusi dopo il boot "
              f"({', '.join(i[:8] for i in interrupted_ids)})")
    else:
        check_na("il riavvio ha intercettato task in corso",
                 "nessun task del marker risulta iniziato/concluso dopo il boot: erano gia' "
                 "conclusi prima del riavvio. La ripresa di task interrotti NON e' dimostrata: "
                 "riesegui prepare e riavvia entro la finestra indicata")

    # 6. eventi di recovery dopo il marker
    rows = db.execute(
        "select type, count(*) from events where ts > ? and type in "
        "('recovery_started','task_interrupted','task_recovered','recovery_completed') group by type",
        (since,),
    ).fetchall()
    found = {r[0]: r[1] for r in rows}
    for event_type in ("recovery_started", "task_interrupted", "task_recovered", "recovery_completed"):
        count = found.get(event_type, 0)
        if event_type in ("task_interrupted", "task_recovered") and not test_valid and not args.ignore_invalid:
            check_na(f"evento {event_type}", f"{count} occorrenze (nessun task interrotto da recuperare)")
        else:
            check(f"evento {event_type}", count > 0, f"{count} occorrenze")

    # 7. task del marker: terminali, tentativi contati, nessun duplicato
    tasks = db.execute(
        f"select id, kind, status, attempts, expert, error, completion_tokens, elapsed_ms "
        f"from tasks where id in ({placeholders})", ids,
    ).fetchall()
    check("task del marker tutti presenti nel DB", len(tasks) == len(ids), f"{len(tasks)}/{len(ids)}")

    duplicated = db.execute(
        "select id, count(*) from tasks group by id having count(*) > 1"
    ).fetchall()
    check("nessun task duplicato nel DB", not duplicated, f"duplicati={len(duplicated)}")

    before_total = marker.get("db_tasks_before")
    after_total = db.execute("select count(*) from tasks").fetchone()[0]
    # prepare_reboot_test.py conta i task DOPO averli creati: il marker lo dichiara
    includes = marker.get("db_tasks_before_includes_marker_tasks", True)
    expected_total = before_total if includes else (before_total + len(ids) if before_total else None)
    check(
        "nessun task perso o creato due volte",
        expected_total is not None and after_total == expected_total,
        f"prima {before_total} task (marker gia' incluso: {includes}), ora {after_total} "
        f"(attesi {expected_total})",
    )

    deadline = time.monotonic() + args.wait
    terminal = {"completed", "failed", "cancelled", "needs_review"}

    while time.monotonic() < deadline:
        statuses = {row[0]: row[2] for row in tasks}
        if all(statuses.get(i) in terminal for i in ids):
            break
        time.sleep(5)
        rows = db.execute(
            f"select id, kind, status, attempts, expert, error, completion_tokens, elapsed_ms "
            f"from tasks where id in ({placeholders})", ids,
        ).fetchall()
        tasks = rows

    interrupted_recovered = 0
    for row in tasks:
        task_id, kind, status, attempts, expert, error, tokens, elapsed = row
        print(f"  task {task_id[:8]} kind={kind} stato={status} attempts={attempts} "
              f"esperto={expert} tokens={tokens} elapsed_ms={elapsed}"
              + (f" error={error}" if error else ""))
        if status in terminal:
            interrupted_recovered += 1
    check("task del marker terminali", interrupted_recovered == len(ids),
          f"{interrupted_recovered}/{len(ids)}")

    attempts_ge2 = [row for row in tasks if (row[3] or 0) >= 2]
    if test_valid or args.ignore_invalid:
        check(
            "almeno un task ha ripreso con attempts >= 2",
            len(attempts_ge2) > 0,
            f"{len(attempts_ge2)} task con attempts >= 2 (la ripresa non e' una nuova esecuzione)",
        )
    else:
        check_na("almeno un task ha ripreso con attempts >= 2",
                 f"{len(attempts_ge2)} task con attempts >= 2: nessun task era in corso al riavvio")

    events_after = db.execute("select count(*) from events").fetchone()[0]
    check(
        "eventi registrati dopo il marker",
        events_after > marker.get("db_events_before", 0),
        f"{marker.get('db_events_before')} -> {events_after} eventi",
    )
    db.close()

    # 7. esperti e memoria di nuovo raggiungibili
    experts = client.get("/experts?refresh=true").json().get("experts", {})
    healthy = [name for name, item in experts.items() if item.get("healthy")]
    check("esperti healthy", len(healthy) >= 4, f"{len(healthy)}/{len(experts)}: {', '.join(sorted(healthy))}")

    stats = client.get("/memory/stats")
    check("memoria consultabile", stats.status_code == 200,
          f"documenti={stats.json().get('documents')} chunk={stats.json().get('chunks')}")

    print("-----")
    verdict = "VALIDO" if test_valid else "NON VALIDO (nessun task in corso al riavvio)"
    print(f"ripresa dopo riavvio: {passed} verifiche passate, {failed} fallite, "
          f"{informational} prove non dimostrabili [{verdict}]")
    if failed == 0 and test_valid and not args.keep_marker:
        MARKER.rename(MARKER.with_suffix(".json.fatto"))
        print(f"marker archiviato in {MARKER.with_suffix('.json.fatto')}")
    elif not test_valid:
        print("marker conservato: riesegui scripts/prepare_reboot_test.py e riavvia entro la finestra")
    if not test_valid and not args.ignore_invalid:
        return 2
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
