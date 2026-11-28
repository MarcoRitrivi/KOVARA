#!/usr/bin/env python3
"""Bootstrap KOVARA Core: directory, database e API key.

Uso:
    .venv/bin/python scripts/bootstrap.py            # crea key 'kovara-local' se assente
    .venv/bin/python scripts/bootstrap.py --rotate   # ruota la chiave esistente
    .venv/bin/python scripts/bootstrap.py --list     # elenca le chiavi (solo metadati)

La chiave in chiaro viene mostrata UNA sola volta e non finisce in file,
documentazione o log.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import Settings  # noqa: E402
import time  # noqa: E402

from core.db import Database  # noqa: E402
from core.security import generate_api_key, list_keys  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap KOVARA Core")
    parser.add_argument("--rotate", action="store_true", help="ruota la chiave esistente")
    parser.add_argument("--list", action="store_true", help="mostra i metadati delle chiavi")
    parser.add_argument("--name", default="kovara-local", help="nome della chiave")
    parser.add_argument(
        "--print-env",
        action="store_true",
        help="stampa la riga export KOVARA_API_KEY=... da incollare nel proprio shell profile",
    )
    args = parser.parse_args()

    settings = Settings.load()
    settings.ensure_dirs()

    if args.list:
        for item in list_keys(settings.keys_path):
            print(f"{item['name']}: creata {item['created_at']:.0f} revoked={item['revoked']}")
        return 0

    db = Database(settings.db_path)
    await db.open()
    await db.set_kv("bootstrap:last_run", str(time.time()))
    await db.close()

    try:
        plain = generate_api_key(args.name, settings.keys_path, rotate_existing=args.rotate)
    except ValueError as exc:
        print(f"[bootstrap] {exc}", file=sys.stderr)
        print("[bootstrap] usa --rotate per una rotazione esplicita.", file=sys.stderr)
        return 1

    print(f"[bootstrap] API key creata per '{args.name}'")
    print(f"[bootstrap] percorso file chiavi: {settings.keys_path} (permessi 0600)")
    print(f"[bootstrap] database: {settings.db_path}")
    print(f"[bootstrap] core in ascolto su http://{settings.host}:{settings.port}")
    print()
    print("Valore della chiave (mostrato una sola volta, non salvarlo nei log):")
    print(plain)
    if args.print_env:
        print()
        print("Riga da aggiungere al proprio shell profile (non salvarla nei file del progetto):")
        print(f"export KOVARA_API_KEY={plain}")
    return 0


if __name__ == "__main__":
    import asyncio

    raise SystemExit(asyncio.run(main()))
