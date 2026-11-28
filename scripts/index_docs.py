#!/usr/bin/env python3
"""Indicizza documenti reali nella memoria KOVARA e prova la ricerca ibrida (Fase 4).

Cosa fa davvero:
- legge file testuali dal progetto (default: README.md, STATO.md, docs/*.md);
- li chunkizza (markdown/codice/testo) e li scrive nelle tabelle memory_* del DB;
- chiede i vettori a Nomic sulla Jetson (porta 8081) con la SOLA chiamata POST /embedding:
  nessun servizio viene avviato, fermato o modificato;
- esegue ricerche reali e stampa punteggi BM25 + coseno + fuso.

Attenzione: scrive nel DB reale (data/kovara.db) se non viene passato --db. Il Core puo'
restare in esecuzione: SQLite WAL + busy_timeout gestiscono la concorrenza, e la memoria
non passa dalla coda dei task (nessun modello generativo viene caricato).

Uso:
    .venv/bin/python scripts/index_docs.py
    .venv/bin/python scripts/index_docs.py --search "come si scarica un modello dalla Jetson"
    .venv/bin/python scripts/index_docs.py --paths docs/MODELS.md --db /tmp/prova.db
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import Settings  # noqa: E402
from core.db import Database  # noqa: E402
from core.experts import ExpertClient  # noqa: E402
from core.memory import MemoryStore  # noqa: E402

DEFAULT_SEARCHES = [
    "come si scarica un modello dalla Jetson",
    "immagine max tokens Vision",
    "test riavvio e rollback llama-swap",
]


def default_paths() -> list[Path]:
    paths = [ROOT / "README.md", ROOT / "STATO.md"]
    paths.extend(sorted((ROOT / "docs").glob("*.md")))
    return [p for p in paths if p.exists()]


async def main_async(args) -> int:
    settings = Settings.load()
    if args.db:
        settings = settings.model_copy(update={"db_path": Path(args.db)})

    spec = settings.experts.get("memory")
    if spec is None:
        print("esperto 'memory' non configurato: niente vettori, solo FTS5", file=sys.stderr)

    paths = [Path(p) for p in args.paths] if args.paths else default_paths()
    if not paths:
        print("nessun file da indicizzare", file=sys.stderr)
        return 2

    db = Database(settings.db_path)
    await db.open()
    client = ExpertClient()
    store = MemoryStore(db, client, settings)
    exit_code = 0

    try:
        print(f"DB: {settings.db_path}")
        if spec is not None:
            health = await client.health(spec)
            print(f"servizio embeddings: {spec.base_url} healthy={health['ok']} ({health['latency_ms']} ms)")
            if not health["ok"]:
                print("ATTENZIONE: Nomic non raggiungibile, l'indicizzazione sara' solo testuale",
                      file=sys.stderr)

        for path in paths:
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                print(f"lettura fallita {path}: {exc}", file=sys.stderr)
                continue
            source = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
            result = await store.index_text(source=source, text=text, kind=args.kind,
                                            max_chars=args.max_chars)
            embedded = result["embedded"]
            note = f"dim {embedded['dim']}" if embedded["ok"] else f"SENZA VETTORI: {embedded['error']}"
            print(f"  {source:28s} kind={result['document']['kind']:8s} "
                  f"v{result['document']['version']} chunk={result['chunks']:3d} chars={result['document']['chars']:6d} "
                  f"embed={note}")
            if not embedded["ok"]:
                exit_code = 1

        stats = await store.stats()
        print(f"\nmemoria: {stats['documents']} documenti, {stats['chunks']} chunk, "
              f"{stats['vectors']} vettori ({stats['vector_bytes']} byte), "
              f"modelli={stats['vector_models']}")
        print("fonti:", ", ".join(f"{s['source']}(v{s['version']})" for s in stats["sources"]))

        searches = args.search or DEFAULT_SEARCHES
        for query in searches:
            found = await store.search(query, limit=args.limit)
            print(f"\n=== ricerca: {query!r}  mode={found['mode']} ===")
            for note in found["notes"]:
                print(f"  nota: {note}")
            for result in found["results"]:
                print(f"  {result['rank']}. [{result['source']} v{result['doc_version']}] "
                      f"heading={result['heading'] or '-'} "
                      f"bm25={result['score_fts_bm25']} cosine={result['score_cosine']} "
                      f"fuso={result['score_fused']}")
                print(f"      {result['text'][:160].replace(chr(10), ' ')}")
            if found["conflicts"]:
                for conflict in found["conflicts"]:
                    print(f"  conflitto dichiarato: {conflict['source']} versioni {conflict['versions']}")
            if not found["results"]:
                print("  (nessun risultato)")
                exit_code = exit_code or 1
    finally:
        await client.aclose()
        await db.close()

    if args.json:
        print(json.dumps(await _final_stats(settings), ensure_ascii=False))
    return exit_code


async def _final_stats(settings: Settings) -> dict:
    db = Database(settings.db_path)
    await db.open()
    try:
        return await db.memory_stats()
    finally:
        await db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Indicizza documenti nella memoria KOVARA (Fase 4)")
    parser.add_argument("--paths", nargs="*", help="file da indicizzare (default README, STATO, docs/*.md)")
    parser.add_argument("--db", help="DB alternativo (default: quello di config)")
    parser.add_argument("--kind", choices=["auto", "markdown", "code", "plain"], default="auto")
    parser.add_argument("--max-chars", type=int, default=1200)
    parser.add_argument("--limit", type=int, default=5, help="risultati per ricerca")
    parser.add_argument("--search", nargs="*", help="query da eseguire dopo l'indicizzazione")
    parser.add_argument("--json", action="store_true", help="stampa finale in JSON")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
