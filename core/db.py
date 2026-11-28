"""Database SQLite KOVARA.

Scelte progettuali (master plan §9):
- un singolo connection + un singolo lock = un solo percorso di scrittura coordinato;
- WAL per lettura concorrente senza bloccare il worker;
- nessuna blob gigante: il DB conserva metadati, coda, eventi, stato esperti.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    dedupe_key TEXT UNIQUE,
    kind TEXT NOT NULL,
    requested_expert TEXT,
    expert TEXT,
    payload TEXT NOT NULL,
    status TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 5,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    model_served TEXT,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    elapsed_ms INTEGER,
    error TEXT,
    result TEXT,
    notes TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, priority DESC, created_at ASC);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    type TEXT NOT NULL,
    task_id TEXT,
    data TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts DESC);

CREATE TABLE IF NOT EXISTS expert_state (
    name TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    loaded_model TEXT,
    expected_model TEXT,
    last_check REAL,
    last_error TEXT,
    in_flight INTEGER NOT NULL DEFAULT 0,
    validated INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS resource_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    cpu_percent REAL,
    ram_used_mb REAL,
    ram_available_mb REAL,
    ram_total_mb REAL,
    swap_used_mb REAL,
    disk_free_mb REAL,
    temperature_c REAL,
    source TEXT
);
CREATE INDEX IF NOT EXISTS idx_resource_samples_ts ON resource_samples(ts DESC);

CREATE TABLE IF NOT EXISTS auth_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    principal TEXT NOT NULL,
    source TEXT,
    ok INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL
);

-- ---- Fase 4: memoria ibrida (Nomic + FTS5) ----
-- Un documento per (source, version): la versione precedente NON viene sovrascritta,
-- viene solo marcata superseded_by (master plan 14.4 e 14.5).
CREATE TABLE IF NOT EXISTS memory_documents (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    kind TEXT NOT NULL,
    version INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    chars INTEGER NOT NULL,
    created_at REAL NOT NULL,
    superseded_by TEXT
);

CREATE INDEX IF NOT EXISTS idx_memory_docs_source ON memory_documents(source, version DESC);

CREATE TABLE IF NOT EXISTS memory_chunks (
    id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES memory_documents(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    heading TEXT,
    text TEXT NOT NULL,
    chars INTEGER NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memory_chunks_doc ON memory_chunks(doc_id, ordinal);

CREATE TABLE IF NOT EXISTS memory_vectors (
    chunk_id TEXT PRIMARY KEY REFERENCES memory_chunks(id) ON DELETE CASCADE,
    dim INTEGER NOT NULL,
    model TEXT,
    vector BLOB NOT NULL,
    created_at REAL NOT NULL
);

-- FTS5 autonoma (copia del testo dei chunk): nessuna trigger, le righe FTS sono
-- scritte/rimosse dallo stesso percorso di scrittura del Core (MemoryStore).
CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    chunk_id UNINDEXED,
    heading,
    text,
    tokenize = 'unicode61 remove_diacritics 2'
);
"""

ACTIVE_STATUSES = ("queued", "running")
RECOVERABLE_STATUSES = ("queued", "paused", "needs_review")

# Colonne aggiunte nel tempo: le tabelle esistenti NON vengono ricreate
# (CREATE TABLE IF NOT EXISTS non le tocca), quindi vengono aggiunte qui.
# ALTER TABLE ADD COLUMN e' non distruttivo: le righe esistenti restano tali.
RESOURCE_SAMPLE_COLUMNS = {
    "ram_total_mb": "REAL",
    "temperature_c": "REAL",
}


def _missing_columns(info_rows: Any, wanted: dict[str, str]) -> list[str]:
    existing = {row[1] for row in info_rows}
    return [f"{name} {decl}" for name, decl in wanted.items() if name not in existing]


@dataclass
class Task:
    id: str
    kind: str
    payload: dict[str, Any]
    status: str = "queued"
    priority: int = 5
    requested_expert: str | None = None
    expert: str | None = None
    dedupe_key: str | None = None
    attempts: int = 0
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    model_served: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    elapsed_ms: int | None = None
    error: str | None = None
    result: str | None = None
    notes: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Task":
        data = dict(row)
        payload = data.pop("payload", "{}")
        try:
            data["payload"] = json.loads(payload)
        except json.JSONDecodeError:
            data["payload"] = {"raw": payload}
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._conn: aiosqlite.Connection | None = None
        self._write_lock: Any = None

    async def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = asyncio.Lock()
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.execute("PRAGMA busy_timeout=5000")
        await self._conn.executescript(SCHEMA)
        # migrazione leggera: DB creati prima della Fase 5 non hanno le colonne
        # aggiunte dopo (ram_total_mb, temperature_c). Le aggiungo se mancano.
        async with self._conn.execute("PRAGMA table_info(resource_samples)") as cursor:
            info_rows = await cursor.fetchall()
        for clause in _missing_columns(info_rows, RESOURCE_SAMPLE_COLUMNS):
            await self._conn.execute(f"ALTER TABLE resource_samples ADD COLUMN {clause}")
        await self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_resource_samples_ts ON resource_samples(ts DESC)"
        )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database non aperto")
        return self._conn

    # ---------------- task ----------------

    async def create_task(self, task: Task) -> Task | None:
        """Inserisce un task. Se dedupe_key è già presente restituisce None
        (nessuna doppia esecuzione accidentale, §8)."""
        async with self._write_lock:
            try:
                await self.conn.execute(
                    """INSERT INTO tasks (id, dedupe_key, kind, requested_expert, expert,
                       payload, status, priority, attempts, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        task.id,
                        task.dedupe_key,
                        task.kind,
                        task.requested_expert,
                        task.expert,
                        json.dumps(task.payload, ensure_ascii=False),
                        task.status,
                        task.priority,
                        task.attempts,
                        task.created_at,
                    ),
                )
                await self.conn.commit()
                return task
            except sqlite3.IntegrityError:
                return None

    async def get_task(self, task_id: str) -> Task | None:
        cursor = await self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
        row = await cursor.fetchone()
        await cursor.close()
        return Task.from_row(row) if row else None

    async def list_tasks(self, status: str | None = None, limit: int = 50) -> list[Task]:
        if status:
            cursor = await self.conn.execute(
                "SELECT * FROM tasks WHERE status = ? ORDER BY priority DESC, created_at ASC LIMIT ?",
                (status, limit),
            )
        else:
            cursor = await self.conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
            )
        rows = await cursor.fetchall()
        await cursor.close()
        return [Task.from_row(r) for r in rows]

    async def claim_next_task(self, worker_id: str) -> Task | None:
        """Prende in carico il task queued prioritario con confronto-e-confronto:
        solo un worker può passare da 'queued' a 'running'."""
        async with self._write_lock:
            cursor = await self.conn.execute(
                """SELECT * FROM tasks WHERE status = 'queued'
                   ORDER BY priority DESC, created_at ASC LIMIT 1"""
            )
            row = await cursor.fetchone()
            await cursor.close()
            if not row:
                return None
            task = Task.from_row(row)
            now = time.time()
            cursor = await self.conn.execute(
                """UPDATE tasks SET status='running', started_at=?, attempts=?,
                          expert=?, notes=COALESCE(notes,'') || ?
                   WHERE id=? AND status='queued'""",
                (now, task.attempts + 1, task.requested_expert, f"[claim:{worker_id}]", task.id),
            )
            await self.conn.commit()
            claimed = cursor.rowcount
            await cursor.close()
            if claimed != 1:
                return None
            task.status = "running"
            task.started_at = now
            task.attempts += 1
            return task

    async def update_task(self, task_id: str, **fields: Any) -> None:
        if not fields:
            return
        keys = ", ".join(f"{k}=?" for k in fields)
        async with self._write_lock:
            await self.conn.execute(
                f"UPDATE tasks SET {keys} WHERE id=?", (*fields.values(), task_id)
            )
            await self.conn.commit()

    async def mark_interrupted(self) -> list[str]:
        """Al riavvio ogni task 'running' diventa 'interrupted' (poi valutato
        dalla coda). Restituisce gli id coinvolti."""
        async with self._write_lock:
            cursor = await self.conn.execute("SELECT id, attempts FROM tasks WHERE status='running'")
            rows = await cursor.fetchall()
            await cursor.close()
            ids = [r["id"] for r in rows]
            if ids:
                placeholders = ",".join("?" * len(ids))
                await self.conn.execute(
                    f"UPDATE tasks SET status='interrupted', finished_at=? WHERE id IN ({placeholders})",
                    (time.time(), *ids),
                )
                await self.conn.commit()
        return ids

    async def queue_counts(self) -> dict[str, int]:
        cursor = await self.conn.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status")
        rows = await cursor.fetchall()
        await cursor.close()
        return {r["status"]: r["n"] for r in rows}

    # ---------------- eventi ----------------

    async def record_event(self, type_: str, task_id: str | None, data: dict[str, Any]) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "INSERT INTO events (ts, type, task_id, data) VALUES (?,?,?,?)",
                (time.time(), type_, task_id, json.dumps(data, ensure_ascii=False)),
            )
            await self.conn.commit()

    async def list_events(
        self,
        limit: int = 100,
        since: float | None = None,
        event_type: str | None = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM events"
        conditions: list[str] = []
        params: list[Any] = []
        if since is not None:
            conditions.append("ts >= ?")
            params.append(since)
        if event_type:
            conditions.append("type = ?")
            params.append(event_type)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(min(1000, max(1, limit)))
        cursor = await self.conn.execute(query, params)
        rows = await cursor.fetchall()
        await cursor.close()
        out = []
        for r in rows:
            item = dict(r)
            try:
                item["data"] = json.loads(item.get("data") or "{}")
            except json.JSONDecodeError:
                pass
            out.append(item)
        return out

    async def event_counts(self, since: float | None = None) -> dict[str, int]:
        """Conteggi per tipo di evento (pannello Notifiche)."""
        query = "SELECT type, COUNT(*) AS n FROM events"
        params: list[Any] = []
        if since is not None:
            query += " WHERE ts >= ?"
            params.append(since)
        query += " GROUP BY type"
        async with self.conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()
        return {row["type"]: int(row["n"]) for row in rows}

    # ---------------- stato esperti ----------------

    async def upsert_expert_state(
        self,
        name: str,
        status: str,
        loaded_model: str | None,
        expected_model: str | None,
        last_error: str | None,
        validated: bool,
        in_flight: int,
    ) -> None:
        async with self._write_lock:
            await self.conn.execute(
                """INSERT INTO expert_state (name, status, loaded_model, expected_model,
                        last_check, last_error, in_flight, validated)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(name) DO UPDATE SET
                        status=excluded.status, loaded_model=excluded.loaded_model,
                        expected_model=excluded.expected_model, last_check=excluded.last_check,
                        last_error=excluded.last_error, in_flight=excluded.in_flight,
                        validated=excluded.validated""",
                (
                    name,
                    status,
                    loaded_model,
                    expected_model,
                    time.time(),
                    last_error,
                    in_flight,
                    1 if validated else 0,
                ),
            )
            await self.conn.commit()

    async def get_expert_states(self) -> dict[str, dict[str, Any]]:
        cursor = await self.conn.execute("SELECT * FROM expert_state")
        rows = await cursor.fetchall()
        await cursor.close()
        return {r["name"]: dict(r) for r in rows}

    # ---------------- risorse ----------------

    async def add_resource_sample(self, sample: dict[str, Any], source: str = "host") -> None:
        async with self._write_lock:
            await self.conn.execute(
                """INSERT INTO resource_samples (ts, cpu_percent, ram_used_mb, ram_available_mb,
                        ram_total_mb, swap_used_mb, disk_free_mb, temperature_c, source)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    sample.get("ts", time.time()),
                    sample.get("cpu_percent"),
                    sample.get("ram_used_mb"),
                    sample.get("ram_available_mb"),
                    sample.get("ram_total_mb"),
                    sample.get("swap_used_mb"),
                    sample.get("disk_free_mb"),
                    sample.get("temperature_c"),
                    source,
                ),
            )
            await self.conn.commit()

    async def list_resource_samples(
        self, since: float | None = None, limit: int = 600
    ) -> list[dict[str, Any]]:
        """Campioni in ordine cronologico crescente (per i grafici)."""
        query = """SELECT ts, cpu_percent, ram_used_mb, ram_available_mb, ram_total_mb,
                          swap_used_mb, disk_free_mb, temperature_c, source
                   FROM resource_samples"""
        params: list[Any] = []
        if since is not None:
            query += " WHERE ts >= ?"
            params.append(since)
        query += " ORDER BY ts DESC LIMIT ?"
        params.append(min(2000, max(1, limit)))
        async with self.conn.execute(query, params) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in reversed(rows)]

    async def count_resource_samples(self) -> dict[str, Any]:
        async with self.conn.execute(
            "SELECT COUNT(*) AS n, MIN(ts) AS first_ts, MAX(ts) AS last_ts FROM resource_samples"
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row or {"n": 0, "first_ts": None, "last_ts": None})

    async def prune_resource_samples(self, before_ts: float) -> int:
        """Retention delle sole serie di risorse: non tocca task, eventi o memoria."""
        async with self._write_lock:
            cursor = await self.conn.execute(
                "DELETE FROM resource_samples WHERE ts < ?", (before_ts,)
            )
            await self.conn.commit()
            return cursor.rowcount or 0

    # ---------------- autenticazione ----------------

    async def record_auth_attempt(self, principal: str, source: str | None, ok: bool) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "INSERT INTO auth_attempts (ts, principal, source, ok) VALUES (?,?,?,?)",
                (time.time(), principal, source, 1 if ok else 0),
            )
            await self.conn.commit()

    async def failed_attempts(self, principal: str, window_seconds: int) -> int:
        cursor = await self.conn.execute(
            "SELECT COUNT(*) AS n FROM auth_attempts WHERE principal=? AND ok=0 AND ts >= ?",
            (principal, time.time() - window_seconds),
        )
        row = await cursor.fetchone()
        await cursor.close()
        return int(row["n"]) if row else 0

    async def auth_window_stats(self, window_seconds: int = 3600) -> dict[str, Any]:
        """Conteggi di autenticazione nella finestra: nessun valore di chiave."""
        cutoff = time.time() - window_seconds
        async with self.conn.execute(
            "SELECT ok, COUNT(*) AS n FROM auth_attempts WHERE ts >= ? GROUP BY ok",
            (cutoff,),
        ) as cursor:
            rows = await cursor.fetchall()
        stats = {"window_seconds": window_seconds, "ok": 0, "failed": 0}
        for row in rows:
            stats["ok" if row["ok"] else "failed"] = int(row["n"])
        return stats

    # ---------------- metriche task (dashboard Fase 5) ----------------

    async def list_finished_task_metrics(self, limit: int = 300) -> list[dict[str, Any]]:
        """Task conclusi (completed/failed) con durata e token: nessuna risposta.
        Limitato a 300 righe per non caricare RAM e banda."""
        async with self.conn.execute(
            """SELECT id, kind, expert, status, model_served, priority, attempts,
                      started_at, finished_at, elapsed_ms, prompt_tokens, completion_tokens,
                      notes, error
               FROM tasks
               WHERE status IN ('completed','failed') AND finished_at IS NOT NULL
               ORDER BY finished_at DESC LIMIT ?""",
            (min(1000, max(1, limit)),),
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    # ---------------- kv ----------------

    async def set_kv(self, key: str, value: str) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "INSERT INTO kv (key, value, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, value, time.time()),
            )
            await self.conn.commit()

    async def get_kv(self, key: str) -> str | None:
        cursor = await self.conn.execute("SELECT value FROM kv WHERE key=?", (key,))
        row = await cursor.fetchone()
        await cursor.close()
        return row["value"] if row else None

    # ---------------- memoria ibrida (Fase 4) ----------------

    async def insert_memory_document(self, *, doc_id: str, source: str, kind: str, version: int,
                                     sha256: str, chars: int, created_at: float) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "INSERT INTO memory_documents (id, source, kind, version, sha256, chars, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (doc_id, source, kind, version, sha256, chars, created_at),
            )
            await self.conn.commit()

    async def latest_memory_document(self, source: str) -> dict[str, Any] | None:
        cursor = await self.conn.execute(
            "SELECT * FROM memory_documents WHERE source=? ORDER BY version DESC LIMIT 1", (source,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        return dict(row) if row else None

    async def mark_memory_superseded(self, doc_id: str, superseded_by: str) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "UPDATE memory_documents SET superseded_by=? WHERE id=?", (superseded_by, doc_id)
            )
            await self.conn.commit()

    async def list_memory_documents(self, limit: int = 50) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT d.*, (SELECT COUNT(*) FROM memory_chunks c WHERE c.doc_id = d.id) AS chunks "
            "FROM memory_documents d ORDER BY d.created_at DESC LIMIT ?", (limit,)
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        return rows

    async def insert_memory_chunks(self, chunks: list[dict[str, Any]]) -> None:
        if not chunks:
            return
        async with self._write_lock:
            await self.conn.executemany(
                "INSERT INTO memory_chunks (id, doc_id, ordinal, heading, text, chars, created_at) "
                "VALUES (:id, :doc_id, :ordinal, :heading, :text, :chars, :created_at)",
                chunks,
            )
            # indicizzazione FTS5 nello stesso percorso di scrittura dei chunk
            await self.conn.executemany(
                "INSERT INTO memory_fts (chunk_id, heading, text) VALUES (:chunk_id, :heading, :text)",
                [
                    {"chunk_id": chunk["id"], "heading": chunk["heading"] or "", "text": chunk["text"]}
                    for chunk in chunks
                ],
            )
            await self.conn.commit()

    async def insert_memory_vectors(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        async with self._write_lock:
            await self.conn.executemany(
                "INSERT INTO memory_vectors (chunk_id, dim, model, vector, created_at) "
                "VALUES (:chunk_id, :dim, :model, :vector, :created_at) "
                "ON CONFLICT(chunk_id) DO UPDATE SET dim=excluded.dim, model=excluded.model, "
                "vector=excluded.vector, created_at=excluded.created_at",
                rows,
            )
            await self.conn.commit()

    async def fts_memory_search(self, match_expression: str, limit: int) -> list[dict[str, Any]]:
        """BM25 di FTS5: il punteggio piu' basso e' il migliore (ordine naturale di SQLite)."""
        if not match_expression:
            return []
        cursor = await self.conn.execute(
            "SELECT chunk_id, heading, bm25(memory_fts) AS score FROM memory_fts "
            "WHERE memory_fts MATCH ? ORDER BY score ASC LIMIT ?",
            (match_expression, limit),
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        return rows

    async def list_memory_vectors(self) -> list[dict[str, Any]]:
        cursor = await self.conn.execute(
            "SELECT chunk_id, dim, model, vector FROM memory_vectors"
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        return rows

    async def get_chunk_texts(self, chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Contenuto e provenienza dei chunk richiesti (una sola query)."""
        if not chunk_ids:
            return {}
        placeholders = ",".join("?" for _ in chunk_ids)
        cursor = await self.conn.execute(
            f"SELECT c.id, c.doc_id, c.ordinal, c.heading, c.text, c.chars, c.created_at, "
            f"d.source, d.version, d.kind FROM memory_chunks c "
            f"JOIN memory_documents d ON d.id = c.doc_id WHERE c.id IN ({placeholders})",
            chunk_ids,
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        return {row["id"]: row for row in rows}

    async def delete_memory_document(self, doc_id: str) -> dict[str, int]:
        """Rimozione completa di un documento: chunk, vettori, righe FTS."""
        cursor = await self.conn.execute("SELECT id FROM memory_chunks WHERE doc_id=?", (doc_id,))
        chunk_ids = [row["id"] for row in await cursor.fetchall()]
        await cursor.close()
        async with self._write_lock:
            if chunk_ids:
                placeholders = ",".join("?" for _ in chunk_ids)
                await self.conn.execute(
                    f"DELETE FROM memory_vectors WHERE chunk_id IN ({placeholders})", chunk_ids
                )
                await self.conn.execute(
                    "DELETE FROM memory_fts WHERE chunk_id IN ({})".format(placeholders), chunk_ids
                )
            await self.conn.execute("DELETE FROM memory_chunks WHERE doc_id=?", (doc_id,))
            await self.conn.execute("DELETE FROM memory_documents WHERE id=?", (doc_id,))
            await self.conn.commit()
        return {"chunks": len(chunk_ids)}

    async def memory_stats(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for table, key in (("memory_documents", "documents"), ("memory_chunks", "chunks"),
                           ("memory_vectors", "vectors")):
            cursor = await self.conn.execute(f"SELECT COUNT(*) AS n FROM {table}")
            row = await cursor.fetchone()
            await cursor.close()
            out[key] = int(row["n"]) if row else 0
        cursor = await self.conn.execute(
            "SELECT DISTINCT dim, model FROM memory_vectors ORDER BY dim"
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        out["vector_models"] = rows
        cursor = await self.conn.execute(
            "SELECT SUM(length(vector)) AS bytes FROM memory_vectors"
        )
        row = await cursor.fetchone()
        await cursor.close()
        out["vector_bytes"] = int(row["bytes"] or 0)
        cursor = await self.conn.execute(
            "SELECT source, MAX(version) AS version, COUNT(*) AS versioni "
            "FROM memory_documents GROUP BY source ORDER BY source"
        )
        rows = [dict(row) for row in await cursor.fetchall()]
        await cursor.close()
        out["sources"] = rows
        return out
