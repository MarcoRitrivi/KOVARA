"""Test Router: selezione esperto, fallback espliciti, motivazione registrata."""

import httpx
import pytest

from core.db import Database
from core.events import EventBus
from core.experts import ExpertClient
from core.model_manager import ModelManager
from core.resources import ResourceMonitor
from core.router import NoExpertAvailable, Router


async def build_router(settings, transport, tmp_path):
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    client = ExpertClient(transport=transport)
    monitor = ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    manager = ModelManager(settings, db, bus, client, monitor)
    return Router(manager), manager, db, client


async def test_code_usa_coder_quando_il_modello_e_caricato(settings, transport, tmp_path):
    settings.experts["coder"].installed = True
    router, manager, db, client = await build_router(settings, transport, tmp_path)
    selection = await router.select("code")
    manager.release(selection.expert)
    # Dal 2026-11-24 Coder e General condividono MiniCPM5-2B, che il server finto serve:
    # quindi la scelta primaria e' Coder, senza fallback.
    assert selection.expert == "coder"
    assert selection.tried == ["coder"]
    assert "fallback" not in selection.motivation
    await client.aclose()
    await db.close()


async def test_code_ricade_su_general_se_il_modello_coder_non_e_servito(settings, transport, tmp_path):
    settings.experts["coder"].installed = True
    # modello dichiarato per Coder ma non servito: il gate lo scarta (nessun esperto fantasma)
    settings.experts["coder"].model_id = "MiniCPM-V-4_7-1B-Q4_K_M.gguf"
    router, manager, db, client = await build_router(settings, transport, tmp_path)
    selection = await router.select("code")
    manager.release(selection.expert)
    assert selection.expert == "general"
    assert "coder" in selection.tried
    assert "fallback" in selection.motivation
    await client.aclose()
    await db.close()


async def test_scelta_prenotata_esplicita(settings, transport, tmp_path):
    router, manager, db, client = await build_router(settings, transport, tmp_path)
    selection = await router.select("general", requested="general")
    manager.release(selection.expert)
    assert selection.expert == "general"
    assert "fallback" not in selection.motivation
    await client.aclose()
    await db.close()


async def test_embeddings_vanno_a_memory(settings, transport, tmp_path):
    router, manager, db, client = await build_router(settings, transport, tmp_path)
    selection = await router.select("embeddings")
    manager.release(selection.expert)
    assert selection.expert == "memory"
    await client.aclose()
    await db.close()


async def test_fallisce_con_motivo_esplicito(settings, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "spento"})

    router, manager, db, client = await build_router(settings, httpx.MockTransport(handler), tmp_path)
    with pytest.raises(NoExpertAvailable) as exc:
        await router.select("code")
    assert exc.value.tried == ["coder", "general"]
    assert "servizio non raggiungibile" in " ".join(exc.value.reasons)
    await client.aclose()
    await db.close()
