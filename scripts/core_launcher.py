#!/usr/bin/env python3
"""Avvio del KOVARA Core: decide il trasporto (http/https) dalla configurazione reale.

Perche' esiste: l'unita' systemd conteneva gli argomenti di uvicorn scritti a mano. Con TLS
attivo sarebbero andati aggiunti a mano anche li', creando due verita' (unit file e config).
Qui gli argomenti vengono costruiti una sola volta da `Settings`, e systemd lancia questo script.

Uso:
    .venv/bin/python scripts/core_launcher.py --check      # cosa sarebbe eseguito, e perche'
    .venv/bin/python scripts/core_launcher.py --exec       # esegue uvicorn (usato da systemd)
    .venv/bin/python scripts/core_launcher.py              # stampa il comando
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import Settings  # noqa: E402


def interpreter(settings: Settings) -> str:
    venv_python = settings.base_dir / ".venv" / "bin" / "python"
    return str(venv_python) if venv_python.exists() else sys.executable


def build_command(settings: Settings) -> list[str]:
    command = [
        interpreter(settings), "-m", "uvicorn", "core.api:app",
        "--host", settings.host, "--port", str(settings.port),
    ]
    if settings.tls_enabled and not settings.tls_active:
        # tls_enabled=True ma i file non ci sono: TLS non viene fingito
        print(
            f"[launcher] KOVARA_TLS_ENABLED=true ma {settings.tls_cert_file} e/o "
            f"{settings.tls_key_file} non esistono: avvio SENZA TLS",
            file=sys.stderr,
        )
    if settings.tls_active:
        command += [
            "--ssl-certfile", str(settings.tls_cert_file),
            "--ssl-keyfile", str(settings.tls_key_file),
        ]
    return command


def describe(settings: Settings) -> str:
    if settings.tls_active:
        why = (f"TLS attivo: certificato {settings.tls_cert_file.name} + chiave "
               f"{settings.tls_key_file.name}")
    else:
        why = "TLS non attivo (KOVARA_TLS_ENABLED non impostato o file mancanti)"
    jwt = "JWT attivo (Bearer accettato)" if settings.jwt_enabled else "JWT non attivo (solo API key)"
    return f"{why} · {jwt} · {settings.scheme}://{settings.host}:{settings.port}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Avvio del Core con trasporto deciso da Settings")
    parser.add_argument("--exec", action="store_true", help="esegui uvicorn (usato da systemd)")
    parser.add_argument("--check", action="store_true", help="stampa comando e motivi, senza eseguire")
    args = parser.parse_args()

    settings = Settings.load()
    command = build_command(settings)
    print(f"[launcher] {describe(settings)}")
    print(f"[launcher] comando: {' '.join(command)}")

    if not args.exec:
        return 0

    # systemd resta il genitore: sostituiamo questo processo con uvicorn (os.execvpe)
    # cosi' il MainPID del service e' davvero uvicorn e Restart= funziona come dichiarato.
    environment = dict(os.environ)
    environment.setdefault("PYTHONUNBUFFERED", "1")
    os.execvpe(command[0], command, environment)
    return subprocess.call(command, cwd=str(settings.base_dir))  # non raggiungibile


if __name__ == "__main__":
    raise SystemExit(main())
