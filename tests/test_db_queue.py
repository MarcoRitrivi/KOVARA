"""Test Database + coda: dedupe, priorita', confronto-e-confronto del claim."""

import asyncio
from pathlib import Path

from core.db import Database, Task


async def create_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "kovara.db")
    await db.open()
    return db


async def test_wal_attivo(tmp_path: Path):
    db = await create_db(tmp_path)
    cursor = await db.conn.execute("PRAGMA journal_mode")
    row = await cursor.fetchone()
    await cursor.close()
    assert row[0].lower() == "wal"
    await db.close()


async def test_dedupe_evita_doppie_esecuzioni(tmp_path: Path):
    db = await create_db(tmp_path)
    first = Task(id="t1", kind="code", payload={"prompt": "a"}, dedupe_key="idem-1")
    second = Task(id="t2", kind="code", payload={"prompt": "a"}, dedupe_key="idem-1")
    assert await db.create_task(first) is not None
    assert await db.create_task(second) is None
    counts = await db.queue_counts()
    assert counts.get("queued") == 1
    await db.close()


async def test_claim_prioritario_e_unico(tmp_path: Path):
    db = await create_db(tmp_path)
    low = Task(id="low", kind="general", payload={"prompt": "x"}, priority=1)
    high = Task(id="high", kind="general", payload={"prompt": "x"}, priority=9)
    await db.create_task(low)
    await db.create_task(high)

    claimed = [await db.claim_next_task("w1") for _ in range(3)]
    ids = [t.id if t else None for t in claimed]
    assert ids == ["high", "low", None]
    # nessun doppione: i due task sono ora 'running', nessun altro claim possibile
    assert all(t is None for t in [await db.claim_next_task("w2")])
    await db.close()


async def test_interrotti_diventano_interrupted(tmp_path: Path):
    db = await create_db(tmp_path)
    await db.create_task(Task(id="r1", kind="general", payload={"prompt": "x"}))
    await db.claim_next_task("w1")
    interrupted = await db.mark_interrupted()
    assert interrupted == ["r1"]
    task = await db.get_task("r1")
    assert task.status == "interrupted"
    await db.close()


async def test_claim_concorrente_non_duplicato(tmp_path: Path):
    db = await create_db(tmp_path)
    await db.create_task(Task(id="c1", kind="general", payload={"prompt": "x"}))
    results = await asyncio.gather(*(db.claim_next_task(f"w{i}") for i in range(4)))
    taken = [r for r in results if r is not None]
    assert len(taken) == 1
    assert taken[0].id == "c1"
    await db.close()


async def test_eventi_persistiti(tmp_path: Path):
    db = await create_db(tmp_path)
    await db.record_event("task_queued", "t1", {"status": "queued"})
    events = await db.list_events()
    assert events[0]["type"] == "task_queued"
    assert events[0]["data"]["status"] == "queued"
    await db.close()
