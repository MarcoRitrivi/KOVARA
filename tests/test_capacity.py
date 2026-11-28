"""Test di contesa di capacita' (esperto occupato) sulla Smart Queue.

Perche' esiste: il 2026-11-25 il test di carico reale (scripts/load_test_core.py) ha mostrato
che 2 task su 4 finivano 'failed' con 'NoExpertAvailable: ... general: esperto occupato'.
Motivo: il semaforo esaurito (max_concurrency = 1, un solo modello generativo per host)
consumava i 3 tentativi disponibili in ~5 s. Non era un errore del task: era il posto occupato.
Regola corretta: il task resta in coda senza consumare tentativi, entro capacity_wait_max_s.
"""

import asyncio

import pytest

from core.db import Database
from core.events import EventBus
from core.experts import ExpertClient
from core.model_manager import ModelManager, ModelUnavailable
from core.queue import SmartQueue
from core.resources import ResourceMonitor
from core.router import NoExpertAvailable, Router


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


async def wait_status(db: Database, task_id: str, wanted: str, timeout: float = 15.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        task = await db.get_task(task_id)
        if task and task.status == wanted:
            return task
        await asyncio.sleep(0.05)
    task = await db.get_task(task_id)
    raise AssertionError(
        f"task {task_id} non arrivato a '{wanted}' (stato: {task.status if task else None})"
    )


async def test_esperto_occupato_rimette_in_coda_senza_consumare_tentativi(settings, transport, tmp_path):
    settings.admission_wait_s = 0.3
    settings.capacity_retry_delay_s = 0.2
    settings.capacity_wait_max_s = 30.0
    queue, db, bus, client, manager = await build(settings, transport, tmp_path)
    await queue.start()

    # Un solo posto per gli esperti generativi: lo prenotiamo noi, dall'esterno.
    spec = await manager.admit("general")
    assert spec.name == "general"

    one, _ = await queue.enqueue("general", {"prompt": "primo"})
    two, _ = await queue.enqueue("general", {"prompt": "secondo"})

    # Il worker prova, trova il semaforo esaurito e deve rimettere in coda.
    task_one = await wait_status(db, one.id, "queued", timeout=10.0)
    assert task_one.attempts == 0, "la contesa di capacita' non deve consumare tentativi"

    manager.release("general")
    done_one = await wait_status(db, one.id, "completed")
    done_two = await wait_status(db, two.id, "completed")
    assert done_one.error is None and done_two.error is None
    assert done_one.attempts == 1, "un solo tentativo reale eseguito"
    assert done_two.attempts == 1

    events = await db.list_events()
    waiting = [e for e in events if e["type"] == "task_waiting_capacity"]
    assert waiting, "deve essere dichiarato un evento di attesa di capacita'"
    waiting_ids = {e["task_id"] for e in waiting}
    assert waiting_ids and waiting_ids <= {one.id, two.id}
    assert all(e["data"].get("attempts_kept") == 0 for e in waiting), \
        "l'evento deve dichiarare che nessun tentativo e stato consumato"
    failed = [e for e in events if e["type"] == "task_failed"]
    assert not failed, f"nessun task_failed previsto in contesa: {failed}"

    await queue.stop()
    await bus.stop()
    await client.aclose()
    await db.close()


async def test_attesa_di_capacita_ha_un_limite_dichiarato(settings, transport, tmp_path):
    settings.admission_wait_s = 0.2
    settings.capacity_retry_delay_s = 0.1
    settings.capacity_wait_max_s = 0.0  # limite gia' superato: il task deve fallire, non attendere per sempre
    queue, db, bus, client, manager = await build(settings, transport, tmp_path)
    await queue.start()

    spec = await manager.admit("general")
    task, _ = await queue.enqueue("general", {"prompt": "occupato"})
    failed = await wait_status(db, task.id, "failed", timeout=10.0)
    assert failed.error and "attesa di capacita'" in failed.error
    assert "esperto occupato" in failed.error or "host expert occupato" in failed.error

    manager.release("general")
    events = await db.list_events()
    assert any(e["type"] == "task_failed" and e["data"].get("action") == "stop" for e in events)

    await queue.stop()
    await bus.stop()
    await client.aclose()
    await db.close()


class StubManager:
    """ModelManager finto: 'host expert occupato' per gli esperti in `capacity_block`.

    Serve a testare SOLO la classificazione del Router, senza dipendere da quali modelli siano
    davvero caricati sulla Jetson in questo momento.
    """

    def __init__(self, settings, capacity_block=()) -> None:
        self.settings = settings
        self.capacity_block = set(capacity_block)
        self.attempted: list[str] = []

    async def admit(self, name: str):
        self.attempted.append(name)
        if name in self.capacity_block:
            raise ModelUnavailable(name, "host expert occupato",
                                   "un altro modello generativo e' in uso su questo host")
        raise ModelUnavailable(name, "modello richiesto non caricato sul server")


async def test_candidato_non_ammissibile_non_maschera_la_contesa(settings):
    """Un candidato strutturalmente ineligible non deve far fallire il task.

    Misurato il 2026-11-25 nel test di carico esteso: un task vision e fallito dopo 3 tentativi
    con 'vision: host expert occupato | general: non accetta immagini'. La causa era nel Router:
    il rifiuto strutturale di 'general' (non accetta immagini) annullava la classificazione di
    contesa di capacita', quindi il task veniva punito invece di attendere.
    """
    router = Router(StubManager(settings, {"vision"}))
    with pytest.raises(NoExpertAvailable) as info:
        await router.select("vision", requires_image=True)
    exc = info.value
    assert exc.capacity_contention is True, \
        "l'unico esperto capace era occupato: e' contesa di capacita', non errore del task"
    assert any("host expert occupato" in reason for reason in exc.reasons)
    assert any("non accetta immagini" in reason for reason in exc.reasons)


async def test_esperto_capace_non_operativo_non_e_contesa(settings):
    """Se l'esperto capace non operativo per un motivo strutturale, il task deve fallire."""
    router = Router(StubManager(settings, set()))
    with pytest.raises(NoExpertAvailable) as info:
        await router.select("vision", requires_image=True)
    assert info.value.capacity_contention is False, \
        "nessun candidato era 'occupato': qui attendere non servirebbe a niente"
    assert any("modello richiesto non caricato" in reason for reason in info.value.reasons)


async def test_contesa_solo_sugli_esperti_valutati(settings):
    """OCR ha tre candidati: se solo 'ocr' occupato ma 'vision' ammissibile, non e' contesa."""

    class HalfOpenManager(StubManager):
        async def admit(self, name: str):
            self.attempted.append(name)
            if name in self.capacity_block:
                raise ModelUnavailable(name, "host expert occupato")
            from core.experts import ExpertSpec
            return ExpertSpec(name=name, label=name, base_url="http://127.0.0.1:1",
                              model_id="x.gguf", modalities=["text", "image"])

    router = Router(HalfOpenManager(settings, {"ocr"}))
    selection = await router.select("ocr", requires_image=True)
    assert selection.expert == "vision", "il fallback deve essere provato prima di arrendersi"
    assert selection.tried == ["ocr", "vision"]
