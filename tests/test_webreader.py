"""Test esperto Web Reader (kind="web"): routing, budget token, esecuzione con screenshot.

Dichiarazione del 2026-11-27: l'esperto che legge gli screenshot delle pagine web usa
MiniCPM-V-4.7-1B (27/34 valori centrati su 20 screenshot reali, content sempre popolato,
6,95 s/caso). Qwen3.5-4B, che pur legge il 100% includendo il reasoning, e' escluso perche'
fuori memoria (residente 4,7-5,3 GB, llama-swap ucciso dall'OOM killer 2 prove su 2) e perche'
consegna la risposta in reasoning_content lasciando content vuoto sotto ~800 token.
NUMERI VERIFICABILI: batteria in /home/marco/test/webread (scripts/valuta.py, scripts/rivaluta.py).
"""

from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest

from core.api import CoreRuntime, create_app
from core.db import Database
from core.events import EventBus
from core.experts import ExpertClient
from core.model_manager import ModelManager
from core.resources import ResourceMonitor
from core.router import (
    DEFAULT_MAX_TOKENS,
    KIND_MAX_TOKENS,
    KNOWN_KINDS,
    ROUTING_RULES,
    Router,
    max_tokens_for_kind,
)
from core.security import generate_api_key

# PNG minimo valido: stessi magic bytes di uno screenshot reale.
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
PNG_B64 = base64.b64encode(PNG_1PX).decode("ascii")
# Modello servito dal server finto di conftest (preload reale della Jetson).
LOADED_MODEL_ID = "MiniCPM5-2B-Q4_K_M.gguf"


def _rendi_ammissibile(settings, nome: str):
    """Esperto dichiarato e con il modello realmente servito dal server finto."""
    spec = settings.experts[nome]
    spec.installed = True
    spec.model_id = LOADED_MODEL_ID
    return spec


def _model_manager_router(settings, transport, tmp_path):
    db = Database(settings.db_path)
    client = ExpertClient(transport=transport)
    monitor = ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    return db, client, monitor


@pytest.fixture
async def core_client(settings, transport):
    settings.ensure_dirs()
    key = generate_api_key("kovara-local", settings.keys_path)
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core",
            headers={"X-API-Key": key},
        ) as client:
            yield client, core


# ---------------- dichiazione della regola (non occultata) ----------------

def test_kind_web_dichiarato_in_regole_e_conosciuto():
    assert "web" in ROUTING_RULES
    assert "web" in KNOWN_KINDS
    # Prima scelta webreader, poi l'altro esperto che accetta immagini, poi general
    # che il Router scarta perche' non accetta immagini (lo dichiara, non lo esegue).
    assert ROUTING_RULES["web"] == ["webreader", "vision", "general"]


def test_esperto_webreader_dichiarato_con_modalita_immagine(settings):
    spec = settings.experts["webreader"]
    assert "image" in spec.modalities
    assert spec.installed is True
    assert spec.role == "completion"
    # Stesso modello del Vision: un profilo llama-swap, due esperti -> nessuno scambio.
    assert spec.model_id == settings.experts["vision"].model_id
    assert spec.base_url == settings.experts["vision"].base_url


def test_budget_token_default_per_kind():
    # Misurato: kind="web" sotto 1200 token consegna content vuoto (finish_reason=length).
    assert max_tokens_for_kind("web") == 1200
    assert KIND_MAX_TOKENS["web"] == 1200
    assert max_tokens_for_kind("code") == DEFAULT_MAX_TOKENS == 1024
    assert max_tokens_for_kind("vision") == DEFAULT_MAX_TOKENS


async def test_preview_web_sceglie_webreader_e_dichiara_general_inammissibile(settings, transport, tmp_path):
    _rendi_ammissibile(settings, "webreader")
    _rendi_ammissibile(settings, "vision")
    db, client, monitor = _model_manager_router(settings, transport, tmp_path)
    await db.open()
    manager = ModelManager(settings, db, EventBus(persist=db), client, monitor)
    router = Router(manager)

    preview = await router.preview("web", None, requires_image=True)
    assert preview["chosen"] == "webreader"
    motivi = {c["expert"]: (c["admissible"], c["reason"]) for c in preview["candidates"]}
    assert motivi["webreader"][0] is True
    # general non e' un fallback possibile per un'immagine: deve essere dichiarato, non taciuto
    assert motivi["general"] == (False, "non accetta immagini")

    await client.aclose()
    await db.close()


# ---------------- API: budget per kind e immagine in base64 ----------------

async def test_task_web_senza_budget_usa_1200_core_lo_dichiara(core_client):
    client, _ = core_client
    response = await client.post("/tasks", json={
        "kind": "web",
        "prompt": "leggi la pagina",
        "image_b64": PNG_B64,
    })
    assert response.status_code == 200, response.text
    task = response.json()["task"]
    assert task["kind"] == "web"
    assert task["payload"]["max_tokens"] == 1200
    # L'immagine in base64 finisce nel descrittore, non in chiaro nella coda come percorso.
    assert task["payload"]["image"]["mime"] == "image/png"
    assert "b64" in task["payload"]["image"]


async def test_task_web_budget_espresso_non_viene_sovrascritto(core_client):
    client, _ = core_client
    response = await client.post("/tasks", json={
        "kind": "web", "prompt": "leggi", "image_b64": PNG_B64, "max_tokens": 300,
    })
    assert response.status_code == 200, response.text
    assert response.json()["task"]["payload"]["max_tokens"] == 300


async def test_task_di_altri_kind_restano_a_1024(core_client):
    client, _ = core_client
    response = await client.post("/tasks", json={"kind": "general", "prompt": "ciao"})
    assert response.status_code == 200, response.text
    assert response.json()["task"]["payload"]["max_tokens"] == 1024


async def test_kind_sconosciuto_rifiutato_non_cade_su_general(core_client):
    client, _ = core_client
    response = await client.post("/tasks", json={"kind": "webread", "prompt": "ciao"})
    assert response.status_code == 422, response.text


async def test_task_web_esegue_lesperto_e_passa_limmagine(core_client, settings):
    """End-to-end con esperto finto: il task web arriva a un esperto che accetta immagini."""
    _rendi_ammissibile(settings, "webreader")
    client, core = core_client
    response = await client.post("/tasks", json={
        "kind": "web",
        "prompt": "estrai i valori della pagina",
        "image_b64": PNG_B64,
        "dedupe_key": "webreader-1",
    })
    assert response.status_code == 200, response.text
    task_id = response.json()["task"]["id"]

    finished = None
    for _ in range(80):
        current = (await client.get(f"/tasks/{task_id}")).json()["task"]
        if current["status"] in {"completed", "failed"}:
            finished = current
            break
        await asyncio.sleep(0.1)

    assert finished is not None, "task non completato: coda ferma"
    assert finished["status"] == "completed", finished["error"]
    assert finished["expert"] == "webreader", finished
    assert finished["kind"] == "web"
    risultato = json.loads(finished["result"])
    # Il server finto annota l'immagine ricevuta: prova che il contenuto multimodale e' partito
    assert "[immagine 1: data:image/png" in risultato["content"], risultato["content"]
