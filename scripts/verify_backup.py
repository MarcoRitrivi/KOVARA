#!/usr/bin/env python3
"""Prova reale di ripristino di uno snapshot KOVARA (master plan §17, criterio §29 n.9).

Non tocca il database attivo. Costruisce una copia isolata del progetto in /tmp, esegue
`scripts/restore.sh --force` dentro quella copia (quindi il percorso di ripristino reale,
con le stesse identiche righe di codice usate in produzione) e verifica che codice,
configurazione e dati siano recuperati e utilizzabili.

    scripts/verify_backup.py                       # usa l'ultimo archivio in ~/KOVARA-backups
    scripts/verify_backup.py --archive PATH        # archivio specifico
    scripts/verify_backup.py --keep                # non cancella la cartella isolata

Le verifiche sui dati sono fatte sul database ripristinato, non su quello in servizio.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from core.config import Settings  # noqa: E402
from core.db import Database  # noqa: E402
from core.experts import ExpertClient  # noqa: E402
from core.memory import MemoryStore, fts_match_expression, unpack_vector  # noqa: E402

IGNORE = shutil.ignore_patterns(".venv", "data", ".git", "__pycache__", ".pytest_cache", ".restore-*")

CHECKED_FILES = [
    "core/api.py",
    "core/queue.py",
    "core/memory.py",
    "core/metrics.py",
    "core/dashboard.py",
    "core/auth_jwt.py",
    "core/config.py",
    "core/static/dashboard.html",
    "core/static/chart.umd.min.js",
    "scripts/core_launcher.py",
    "scripts/make_tls_cert.py",
    "scripts/verify_dashboard.py",
    "tests/test_auth_sessions.py",
    "config/experts.json",
    "config/jetson/swap.yaml",
    "docs/OPERATIONS.md",
    "tests/test_api.py",
    "tests/test_dashboard.py",
    "STATO.md",
    "masterplan.md",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def latest_archive() -> Path | None:
    backup_dir = Path(os.environ.get("KOVARA_BACKUP_DIR", Path.home() / "KOVARA-backups"))
    archives = sorted(backup_dir.glob("kovara-*.tar.gz"))
    return archives[-1] if archives else None


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[bool, str]] = []

    def check(self, ok: bool, label: str, detail: str = "") -> bool:
        self.rows.append((ok, f"{label}{': ' + detail if detail else ''}"))
        print(f"  {'OK  ' if ok else 'FAIL'} {label}{': ' + detail if detail else ''}")
        return ok

    @property
    def failed(self) -> list[str]:
        return [text for ok, text in self.rows if not ok]


def make_sandbox(archive: Path) -> Path:
    stamp = archive.name.replace(".tar.gz", "")
    sandbox = Path(tempfile.gettempdir()) / f"kovara-restore-{stamp}"
    if sandbox.exists():
        shutil.rmtree(sandbox)
    shutil.copytree(PROJECT_DIR, sandbox, ignore=IGNORE, symlinks=True)
    return sandbox


def run_restore(sandbox: Path, archive: Path) -> tuple[int, str]:
    completed = subprocess.run(
        ["bash", str(sandbox / "scripts" / "restore.sh"), str(archive), "--force"],
        cwd=sandbox, capture_output=True, text=True, timeout=300,
    )
    print("\n".join(completed.stdout.strip().splitlines()))
    if completed.stderr.strip():
        print("[stderr]", completed.stderr.strip())
    return completed.returncode, completed.stderr


def check_code(sandbox: Path, report: Report) -> None:
    for rel in CHECKED_FILES:
        live, restored = PROJECT_DIR / rel, sandbox / rel
        if not restored.exists():
            report.check(False, f"ripristinato assente {rel}")
            continue
        same = live.exists() and sha256(live) == sha256(restored)
        report.check(same, f"{rel} identico al progetto in servizio",
                     "digest diverso" if not same else "")


def check_db(sandbox: Path, report: Report) -> sqlite3.Connection | None:
    db_file = sandbox / "data" / "kovara.db"
    if not report.check(db_file.exists(), "database ripristinato presente", str(db_file)):
        return None
    con = sqlite3.connect(db_file)
    counts = {}
    for table in ("tasks", "events", "memory_documents", "memory_chunks", "memory_vectors"):
        counts[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    report.check(True, "conteggi nel database ripristinato",
                 ", ".join(f"{k}={v}" for k, v in counts.items()))
    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    report.check(integrity == "ok", "PRAGMA integrity_check", integrity)

    match = fts_match_expression("model manager swap")
    rows = con.execute(
        "SELECT chunk_id, rank FROM memory_fts WHERE memory_fts MATCH ? LIMIT 3", (match,),
    ).fetchall()
    report.check(len(rows) > 0, "indice FTS5 utilizzato nel database ripristinato",
                 f"{len(rows)} corrispondenze esatte per 'model manager swap'")

    blob = con.execute("SELECT vector FROM memory_vectors LIMIT 1").fetchone()
    dim = len(unpack_vector(blob[0], 768)) if blob else 0
    report.check(dim == 768, "vettori Nomic presenti nel database ripristinato", f"dimensione {dim}")
    return con


async def check_memory_search(sandbox: Path, report: Report) -> None:
    settings = Settings.load()
    settings.db_path = sandbox / "data" / "kovara.db"
    db = Database(settings.db_path)
    client = ExpertClient()
    memory = MemoryStore(db, client, settings)
    try:
        await db.open()
        result = await memory.search("come viene ricaricata la configurazione llama-swap", limit=4)
        mode, results = result.get("mode"), result.get("results", [])
        report.check(mode in ("hybrid", "fts_only") and len(results) > 0,
                     "ricerca sul database ripristinato", f"mode={mode} risultati={len(results)}")
        if results:
            top = results[0]
            report.check(True, "miglior risultato",
                         f"{top.get('source')} fused={top.get('score_fused')} "
                         f"bm25={top.get('score_fts_bm25')} cosine={top.get('score_cosine')}")
    finally:
        await db.close()
        await client.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(description="prova reale di ripristino snapshot KOVARA")
    parser.add_argument("--archive", type=Path, help="archivio tar.gz da ripristinare")
    parser.add_argument("--keep", action="store_true", help="non cancellare la copia isolata")
    args = parser.parse_args()

    archive = args.archive or latest_archive()
    if archive is None or not Path(archive).exists():
        print("[verify-backup] nessun archivio trovato in ~/KOVARA-backups", file=sys.stderr)
        return 1
    archive = Path(archive).resolve()
    stamp = archive.name.replace(".tar.gz", "")
    db_copy = archive.parent / f"{stamp}.db"
    print(f"[verify-backup] archivio: {archive}")
    print(f"[verify-backup] copia database dello stesso stamp: {'presente' if db_copy.exists() else 'ASSENTE'}")

    report = Report()
    sandbox = make_sandbox(archive)
    print(f"[verify-backup] copia isolata: {sandbox} (il database in servizio non viene toccato)")

    try:
        code, err = run_restore(sandbox, archive)
        report.check(code == 0, "scripts/restore.sh --force eseguito nella copia isolata",
                     f"exit {code}" + (f" {err.strip()}" if err.strip() else ""))
        check_code(sandbox, report)
        report.check(not (sandbox / "data" / "api_keys.json").exists(),
                     "chiavi ASSENTI dal ripristino", "scelta documentata: i segreti non vanno nei backup")
        con = check_db(sandbox, report)
        if con is not None:
            con.close()
        # Seconda passata: ora nella copia esiste un database, la procedura deve conservarlo
        code2, err2 = run_restore(sandbox, archive)
        report.check(code2 == 0, "restore consecutivo su un database gia' presente",
                     f"exit {code2}" + (f" {err2.strip()}" if err2.strip() else ""))
        report.check(any(sandbox.glob("data/kovara.db.pre-*")),
                     "database precedente conservato dalla procedura di restore",
                     ", ".join(p.name for p in sorted(sandbox.glob("data/kovara.db.pre-*"))))
        if con is not None:
            asyncio.run(check_memory_search(sandbox, report))
    finally:
        if args.keep:
            print(f"[verify-backup] copia conservata in {sandbox}")
        else:
            shutil.rmtree(sandbox, ignore_errors=True)

    total = len(report.rows)
    failed = report.failed
    print(f"\n[verify-backup] esito: {total - len(failed)}/{total} verifiche superate")
    for row in failed:
        print(f"[verify-backup] FALLITO: {row}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
