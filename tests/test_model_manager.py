"""Test ModelManager: stato reale, gate di ammissione, protezione Nomic.

Il server finto imita quello reale: /v1/models elenca SOLO il modello
caricato e /v1/chat/completions risponde con quel modello qualunque id si
richieda. Il gate serve esattamente a impedire risposte dall'esperto sbagliato.
"""

import json

import httpx
import pytest

from core.db import Database
from core.events import EventBus
from core.experts import ExpertClient, extract_vectors
from core.model_manager import ModelManager, ModelUnavailable, basename_of
from core.resources import ResourceMonitor


async def build_manager(settings, transport, tmp_path, monitor=None):
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    client = ExpertClient(transport=transport)
    monitor = monitor or ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    manager = ModelManager(settings, db, bus, client, monitor)
    return manager, db, bus, client


async def test_general_risulta_caricato(settings, transport, tmp_path):
    manager, db, _, client = await build_manager(settings, transport, tmp_path)
    status = await manager.probe("general")
    assert status.healthy is True
    assert status.matches is True
    expected = basename_of(settings.experts["general"].model_id)
    assert any(expected == basename_of(m) for m in status.served_models)
    spec = await manager.admit("general")
    assert spec.name == "general"
    manager.release("general")
    assert manager._in_flight["general"] == 0
    await client.aclose()
    await db.close()


async def test_coder_non_ammesso_perche_non_installato(settings, transport, tmp_path):
    # Il flag dipende da config/experts.json: lo fissiamo qui per testare la regola,
    # non lo stato reale del disco.
    settings.experts["coder"].installed = False
    manager, db, _, client = await build_manager(settings, transport, tmp_path)
    with pytest.raises(ModelUnavailable) as exc:
        await manager.admit("coder")
    assert exc.value.reason == "modello non installato sulla Jetson"
    await client.aclose()
    await db.close()


async def test_coder_installato_ma_non_caricato_da_mismatch(settings, transport, tmp_path):
    # Scenario a modelli separati (come la configurazione precedente al 2026-11-24):
    # il server finto serve MiniCPM5-2B, qui Coder chiede un modello diverso.
    settings.experts["coder"].installed = True
    settings.experts["coder"].model_id = "LFM2.5-8B-A1B-UD-Q3_K_M.gguf"
    manager, db, _, client = await build_manager(settings, transport, tmp_path)
    status = await manager.probe("coder")
    assert status.healthy is True
    assert status.matches is False
    with pytest.raises(ModelUnavailable) as exc:
        await manager.admit("coder")
    assert exc.value.reason == "modello richiesto non caricato sul server"
    events = await db.list_events()
    assert any(e["type"] == "expert_model_mismatch" for e in events)
    await client.aclose()
    await db.close()


async def test_esperto_embedding_non_genera_mismatch(settings, transport, tmp_path):
    # 'memory' non dichiara un modello (model_id null) e llama-embed non espone /v1/models:
    # prima del fix ogni probe pubblicava expert_model_mismatch con expected=null e served=[]
    # (misurato sul Core reale il 2026-11-25: 29 eventi di rumore nel pannello Log).
    manager, db, _, client = await build_manager(settings, transport, tmp_path)
    assert settings.experts["memory"].model_id is None
    status = await manager.probe("memory")
    assert status.healthy is True
    assert status.expected_model is None
    assert status.matches is False  # niente da confrontare
    for _ in range(3):
        await manager.probe("memory")
    events = await db.list_events()
    assert not any(e["type"] == "expert_model_mismatch" for e in events), \
        "un esperto senza modello dichiarato non puo' essere in mismatch"
    states = await db.get_expert_states()
    assert states["memory"]["validated"] == 1, "servizio sano e installato: validato"
    # un task di embedding passa comunque il gate di ammissione
    spec = await manager.admit("memory")
    assert spec.name == "memory"
    manager.release("memory")
    await client.aclose()
    await db.close()


def test_basename_of_confronta_percorsi_e_id():
    assert basename_of("/home/jetson/ai/models/x/LFM2.5-8B-A1B-UD-Q3_K_M.gguf") == \
        basename_of("lfm2.5-8b-a1b-ud-q3_k_m.gguf")


async def test_servizio_giu_non_ammissibile(settings, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "server spento"})

    manager, db, _, client = await build_manager(settings, httpx.MockTransport(handler), tmp_path)
    with pytest.raises(ModelUnavailable) as exc:
        await manager.admit("general")
    assert exc.value.reason == "servizio non raggiungibile"
    state = await db.get_expert_states()
    assert state["general"]["status"] == "offline"
    await client.aclose()
    await db.close()


async def test_gate_risorse_blocca_e_emette_avviso(settings, transport, tmp_path):
    monitor = ResourceMonitor(min_free_ram_mb=999999, watch_path=settings.base_dir)
    manager, db, bus, client = await build_manager(settings, transport, tmp_path, monitor=monitor)
    with pytest.raises(ModelUnavailable) as exc:
        await manager.admit("general")
    assert exc.value.reason == "risorse insufficienti"
    events = await db.list_events()
    assert any(e["type"] == "resource_warning" for e in events)
    await client.aclose()
    await db.close()


async def test_concorrenza_un_solo_modello(settings, transport, tmp_path):
    settings.admission_wait_s = 0.05
    manager, db, _, client = await build_manager(settings, transport, tmp_path)
    await manager.admit("general")
    with pytest.raises(ModelUnavailable) as exc:
        await manager.admit("general")
    assert exc.value.reason == "esperto occupato"
    manager.release("general")
    spec = await manager.admit("general")
    assert spec.name == "general"
    manager.release("general")
    await client.aclose()
    await db.close()


async def test_memory_protetta_non_esclusa(settings, transport, tmp_path):
    manager, db, _, client = await build_manager(settings, transport, tmp_path)
    spec = await manager.admit("memory")
    assert spec.protected is True
    assert spec.role == "embeddings"
    manager.release("memory")
    embeddings = await client.embed(spec, ["prova"])
    # il transport finto produce vettori deterministici dim=16 (vedi conftest.fake_vector)
    assert len(embeddings) == 1 and len(embeddings[0]) == 16
    await client.aclose()
    await db.close()


def test_extract_vectori_accetta_il_formato_reale_di_nomic():
    """llama-embed (Nomic, 8081) restituisce l'embedding annidato: [[...]]. Misurato."""
    nested = [{"index": 0, "embedding": [[0.1, 0.2, 0.3]]}, {"index": 1, "embedding": [[0.4, 0.5, 0.6]]}]
    assert extract_vectors(nested) == [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]
    assert extract_vectors([{"index": 0, "embedding": [0.1, 0.2]}]) == [[0.1, 0.2]]
    assert extract_vectors({"embedding": [[0.7, 0.8]]}) == [[0.7, 0.8]]
    assert extract_vectors({"data": [{"embedding": [0.9, 0.11]}]}) == [[0.9, 0.11]]
    assert extract_vectors([]) == []
    assert extract_vectors({"error": "nessun embedding"}) == []


async def test_embed_reale_contro_il_formato_annidato(settings):
    """embed() contro un transport che replica la risposta reale di llama-embed."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        payload = [{"index": i, "embedding": [[float(i + 1), 0.5, 0.25]]} for i in range(len(body["input"]))]
        return httpx.Response(200, json=payload)

    spec = settings.experts["memory"]
    client = ExpertClient(transport=httpx.MockTransport(handler))
    try:
        vectors = await client.embed(spec, ["primo testo", "secondo testo"])
        assert vectors == [[1.0, 0.5, 0.25], [2.0, 0.5, 0.25]]
    finally:
        await client.aclose()
