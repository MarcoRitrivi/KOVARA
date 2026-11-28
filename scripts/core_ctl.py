#!/usr/bin/env python3
"""Controllo del processo KOVARA Core (start / stop / restart / status).

Perche' esiste: il riavvio manuale documentato (`kill $(pgrep -f "[u]vicorn core.api")`)
ha ucciso anche la shell che lo eseguiva, perche' il pattern cercato compare nella riga
di comando di chi cerca (incidente reale del 2026-11-24). Qui il PID viene letto da /proc
filtrando l'eseguibile, e il riavvio riusa gli argomenti del processo fermato (il Core
reale gira su 0.0.0.0:8082 per decisione dell'operatore).

Uso:
    .venv/bin/python scripts/core_ctl.py status
    .venv/bin/python scripts/core_ctl.py restart
    .venv/bin/python scripts/core_ctl.py stop
    .venv/bin/python scripts/core_ctl.py start
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import Settings  # noqa: E402

MARKER = "core.api" + ":app"  # assemblato qui: la riga di comando di questo script non si auto-matcha


def find_core() -> tuple[int | None, list[str]]:
    """PID e argv del Core letti da /proc, considerando solo eseguibili python/uvicorn."""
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
        executable = Path(argv[0]).name
        if not (executable == "uvicorn" or executable.startswith("python")):
            continue
        if MARKER not in " ".join(argv) or "uvicorn" not in " ".join(argv):
            continue
        return pid, argv
    return None, []


def systemd_unit(pid: int | None) -> str | None:
    """Unita' systemd che possiede il processo, letta da /proc/<pid>/cgroup.

    Serve per non_confondere_ due modi di gestione dello stesso Core: un pid gestito da
    systemd va controllato con systemctl, ucciderlo a mano fa scattare il Restart del service.
    """
    if pid is None:
        return None
    try:
        cgroup = (Path("/proc") / str(pid) / "cgroup").read_text()
    except OSError:
        return None
    for line in cgroup.splitlines():
        _, _, path = line.partition(":")
        for part in path.split("/"):
            if part.endswith(".service") and part != "init.scope":
                return part[:-len(".service")]
    return None


def spawn(settings: Settings, argv: list[str] | None = None) -> tuple[subprocess.Popen, list[str]]:
    log_path = settings.base_dir / "data" / "logs" / "uvicorn.out"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    use = list(argv) if argv else [
        sys.executable, str(settings.base_dir / "scripts" / "core_launcher.py"), "--exec"
    ]
    if not Path(use[0]).is_absolute():
        candidate = settings.base_dir / use[0]
        use[0] = str(candidate) if candidate.exists() else sys.executable
    with log_path.open("a") as log_file:
        process = subprocess.Popen(
            use, cwd=str(settings.base_dir), stdout=log_file, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    return process, use


def health(settings: Settings, timeout: float = 3.0) -> dict | None:
    """`/health` con lo stesso trasporto del servizio: https con il CA autoprodotto, poi http."""
    errors: list[str] = []
    for base, verify in settings.client_targets():
        try:
            response = httpx.get(f"{base}/health", timeout=timeout, verify=verify)
        except Exception as exc:
            errors.append(f"{base}: {type(exc).__name__}")
            continue
        if response.status_code == 200:
            return response.json()
        errors.append(f"{base}: HTTP {response.status_code}")
    if errors:
        print(f"[core_ctl] health non raggiungibile ({' | '.join(errors)})")
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Controllo del processo KOVARA Core")
    parser.add_argument("action", choices=["status", "start", "stop", "restart"])
    parser.add_argument("--wait", type=float, default=30.0, help="secondi di attesa per il riavvio")
    args = parser.parse_args()

    settings = Settings.load()
    pid, argv = find_core()
    live = health(settings)

    if args.action == "status":
        unit = systemd_unit(pid)
        manager = f"systemd ({unit}.service)" if unit else "processo avviato a mano"
        print(f"[core_ctl] processo: pid={pid} gestito da: {manager}")
        print(f"[core_ctl] argv={' '.join(argv) if argv else '-'}")
        if unit:
            print(f"[core_ctl] per gestirlo: systemctl status|restart|stop {unit}.service")
        print(f"[core_ctl] health: {live if live else 'non raggiungibile'}")
        return 0 if (pid and live) else 1

    if args.action in {"stop", "restart"}:
        unit = systemd_unit(pid)
        if unit:
            print(f"[core_ctl] rifiuto: il Core (pid {pid}) e' gestito da systemd ({unit}.service)")
            print(f"[core_ctl] usare: systemctl {('restart' if args.action == 'restart' else 'stop')} {unit}.service")
            print("[core_ctl] fermarlo a mano farebbe scattare il Restart= del service")
            return 1

    if args.action == "stop":
        if pid is None:
            print("[core_ctl] nessun processo Core trovato")
            return 0
        print(f"[core_ctl] SIGTERM a pid {pid}")
        os.kill(pid, signal.SIGTERM)
        for _ in range(int(args.wait * 2)):
            if find_core()[0] is None:
                print("[core_ctl] Core fermato")
                return 0
            time.sleep(0.5)
        print("[core_ctl] il Core non si e' fermato entro il tempo atteso")
        return 1

    if args.action == "start":
        if pid is not None:
            print(f"[core_ctl] Core gia' attivo: pid={pid}")
            return 0
        process, used = spawn(settings)
        print(f"[core_ctl] avviato pid={process.pid} argv={' '.join(used)}")
        for _ in range(int(args.wait * 2)):
            live = health(settings)
            if live:
                print(f"[core_ctl] health: {live}")
                return 0
            time.sleep(0.5)
        print("[core_ctl] avviato ma health non raggiungibile: controllare data/logs/uvicorn.out")
        return 1

    # restart
    if pid is None:
        print("[core_ctl] nessun Core in esecuzione: lo avvio direttamente")
        process, used = spawn(settings)
        print(f"[core_ctl] avviato pid={process.pid} argv={' '.join(used)}")
        return 0 if health(settings) else 1

    print(f"[core_ctl] SIGTERM a pid {pid} (argv={' '.join(argv)})")
    os.kill(pid, signal.SIGTERM)
    for _ in range(int(args.wait * 2)):
        if find_core()[0] is None:
            break
        time.sleep(0.5)
    process, used = spawn(settings, argv)  # stessi argomenti del processo fermato
    print(f"[core_ctl] riavviato pid={process.pid} argv={' '.join(used)}")
    for _ in range(int(args.wait * 2)):
        live = health(settings)
        if live:
            print(f"[core_ctl] health: {live}")
            return 0
        time.sleep(0.5)
    print("[core_ctl] riavviato ma health non raggiungibile: controllare data/logs/uvicorn.out")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
