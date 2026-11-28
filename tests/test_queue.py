"""Test end-to-end della Smart Queue con esperto finto (nessun modello reale).

Casi coperti: completamento, motivazione del router persistita, tool call
riconosciuti, nessuna doppia esecuzione, ripresa dopo riavvio, annullamento,
blocco su model mismatch.
"""

import asyncio
import json

import pytest

from core.db import Database, Task
from core.events import EventBus
from core.experts import CompletionResult, ExpertClient
from core.model_manager import ModelManager
from core.queue import SmartQueue
from core.resources import ResourceMonitor
from core.router import Router


async def build(settings, transport, tmp_path):
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    await bus.start()
    client = ExpertClient(transport=transport)
    monitor = ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    manager = ModelManager(settings, db, bus, client, monitor)
    router = Router(manager)
    queue = SmartQueue(settings, db, bus, router, manager, client)
    return queue, db, bus, client, manager


async def wait_status(db: Database, task_id: str, wanted: str, timeout: float = 8.0) -> Task:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        task = await db.get_task(task_id)
        if task and task.status == wanted:
            return task
        await asyncio.sleep(0.05)
    task = await db.get_task(task_id)
    raise AssertionError(f"task {task_id} non arrivato a '{wanted}' (stato: {task.status if task else None})")


async def teardown(queue, db, bus, client):
    await queue.stop()
    await bus.stop()
    await client.aclose()
    await db.close()


async def test_task_completa_con_risposta_e_modello_verificato(settings, transport, tmp_path):
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()
    task, created = await queue.enqueue("general", {"prompt": "spiega le frazioni"})
    assert created is True
    done = await wait_status(db, task.id, "completed")

    assert done.expert == "general"
    assert "MiniCPM5-2B-Q4_K_M.gguf" in (done.model_served or "")
    assert "kind=general" in (done.notes or "")
    result = json.loads(done.result)
    assert "frazioni" in result["content"]
    assert result["expert"] == "general"
    assert result["degraded"] is None
    assert done.completion_tokens == 25

    events = await db.list_events()
    types = {e["type"] for e in events}
    assert {"task_created", "task_queued", "task_started", "task_completed"} <= types
    await teardown(queue, db, bus, client)


async def test_nessuna_doppia_esecuzione_con_dedupe(settings, transport, tmp_path):
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()
    first, created_first = await queue.enqueue("general", {"prompt": "x"}, dedupe_key="job-1")
    second, created_second = await queue.enqueue("general", {"prompt": "x"}, dedupe_key="job-1")
    assert created_first is True
    assert created_second is False
    assert second.id == first.id

    done = await wait_status(db, first.id, "completed")
    counts = await db.queue_counts()
    assert counts.get("completed") == 1
    assert done.attempts == 1
    await teardown(queue, db, bus, client)


async def test_tool_call_riconosciuti_nel_risultato(settings, transport, monkeypatch, tmp_path):
    async def fake_chat(self, spec, messages, **kwargs):
        return CompletionResult(
            content='call needed\n<function name="read_file">\n'
            '<param name="path">/tmp/x</param>\n</function>',
            reasoning=None,
            model_served="/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf",
            completion_tokens=30,
            elapsed_ms=100,
        )

    monkeypatch.setattr(ExpertClient, "chat", fake_chat)
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()
    task, _ = await queue.enqueue("code", {"prompt": "leggi il file"})
    done = await wait_status(db, task.id, "completed")
    result = json.loads(done.result)
    assert result["tool_calls"][0]["function"]["name"] == "read_file"
    assert result["tool_calls"][0]["function"]["arguments"] == {"path": "/tmp/x"}
    await teardown(queue, db, bus, client)


async def test_content_vuoto_dichiarato_degradato(settings, transport, monkeypatch, tmp_path):
    """Modello ragionante che esaurisce il budget: la risposta finisce in reasoning.
    Il task resta 'completed' ma la degradazione viene dichiarata nel risultato e come
    evento (comportamento misurato 2026-11-24: MiniCPM5-2B con 400 token, content 0,
    reasoning 1566 caratteri, finish_reason=length)."""

    async def reasoning_only_chat(self, spec, messages, **kwargs):
        return CompletionResult(
            content="",
            reasoning="Thinking Process: 1.分析 la richiesta ...",
            model_served="/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf",
            completion_tokens=400,
            elapsed_ms=22000,
            raw={"finish_reason": "length"},
        )

    monkeypatch.setattr(ExpertClient, "chat", reasoning_only_chat)
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()
    task, _ = await queue.enqueue("general", {"prompt": "25 accorgimenti", "max_tokens": 400})
    done = await wait_status(db, task.id, "completed")
    result = json.loads(done.result)
    assert result["content"] == ""
    assert result["degraded"] == "content_vuoto_budget_esaurito"
    assert result["finish_reason"] == "length"
    events = await db.list_events()
    degraded_events = [e for e in events if e["type"] == "task_completed_degraded"]
    assert len(degraded_events) == 1
    assert degraded_events[0]["data"]["degraded"] == "content_vuoto_budget_esaurito"
    assert degraded_events[0]["data"]["chars_reasoning"] > 0
    await teardown(queue, db, bus, client)


async def test_content_vuoto_senza_budget_esaurito_dichiara_content_vuoto(
    settings, transport, monkeypatch, tmp_path
):
    """Se il modello chiude con finish_reason=stop ma non scrive in content, la
    degradazione dichiarata e' 'content_vuoto' (non si chiama esaurimento budget)."""

    async def silent_chat(self, spec, messages, **kwargs):
        return CompletionResult(
            content="   ",
            reasoning="solo reasoning",
            model_served="/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf",
            completion_tokens=12,
            elapsed_ms=100,
            raw={"finish_reason": "stop"},
        )

    monkeypatch.setattr(ExpertClient, "chat", silent_chat)
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()
    task, _ = await queue.enqueue("general", {"prompt": "x"})
    done = await wait_status(db, task.id, "completed")
    result = json.loads(done.result)
    assert result["degraded"] == "content_vuoto"
    await teardown(queue, db, bus, client)


async def test_model_mismatch_blocca_il_task(settings, transport, monkeypatch, tmp_path):
    async def wrong_model_chat(self, spec, messages, **kwargs):
        return CompletionResult(
            content="risposta ma dal modello sbagliato",
            reasoning=None,
            model_served="/home/jetson/ai/models/other/WRONG.gguf",
            completion_tokens=10,
            elapsed_ms=50,
        )

    monkeypatch.setattr(ExpertClient, "chat", wrong_model_chat)
    settings.max_attempts = 2
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()
    task, _ = await queue.enqueue("general", {"prompt": "x"})
    failed = await wait_status(db, task.id, "failed")
    assert "model_mismatch" in (failed.error or "")
    assert failed.attempts == settings.max_attempts
    events = await db.list_events()
    assert any(e["type"] == "task_failed" for e in events)
    await teardown(queue, db, bus, client)


async def test_riavvio_riprende_i_task_in_esecuzione(settings, transport, tmp_path):
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    # simula un crash: un task risulta 'running' ma nessun worker lo possiede
    orphan = Task(id="orphan-1", kind="general", payload={"prompt": "x"}, attempts=1)
    await db.create_task(orphan)
    await db.update_task("orphan-1", status="running", started_at=1.0)

    recovered = await queue.start()
    assert recovered == 1
    task = await db.get_task("orphan-1")
    assert task.status == "queued"
    done = await wait_status(db, "orphan-1", "completed")
    assert done.attempts == 2

    events = await db.list_events()
    types = {e["type"] for e in events}
    assert {"recovery_started", "task_interrupted", "task_recovered", "recovery_completed"} <= types
    await teardown(queue, db, bus, client)


async def test_riavvio_con_tentativi_esauriti_diventa_needs_review(settings, transport, tmp_path):
    settings.max_attempts = 2
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    stale = Task(id="stale-1", kind="general", payload={"prompt": "x"}, attempts=2)
    await db.create_task(stale)
    await db.update_task("stale-1", status="running", started_at=1.0)

    await queue.start()
    task = await db.get_task("stale-1")
    assert task.status == "needs_review"

    resumed = await queue.resume("stale-1")
    assert resumed is not None and resumed.status == "queued"
    done = await wait_status(db, "stale-1", "completed")
    assert done.attempts == 3
    await teardown(queue, db, bus, client)


async def test_pausa_e_annullamento_del_task(settings, transport, tmp_path):
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    # nessun worker avviato: i task restano in coda
    task, _ = await queue.enqueue("general", {"prompt": "x"}, dedupe_key="cancel-1")
    paused = await queue.pause(task.id)
    assert paused.status == "paused"
    # un task paused non viene prelevato
    assert await db.claim_next_task("w0") is None
    resumed = await queue.resume(task.id)
    assert resumed.status == "queued"
    cancelled = await queue.cancel(task.id)
    assert cancelled.status == "cancelled"
    await asyncio.sleep(0.2)
    events = await db.list_events()
    assert not any(e["type"] == "task_started" for e in events)
    await teardown(queue, db, bus, client)
