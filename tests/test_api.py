"""Test API: autenticazione, rate limit, creazione e consultazione task.

L'app è provata con ASGITransport + esperto finto: nessuna chiamata reale alla
Jetson e nessun modello caricato durante i test.
"""

import asyncio

import httpx
import pytest

from core.api import CoreRuntime, create_app
from core.security import generate_api_key


@pytest.fixture
async def core_client(settings, transport):
    settings.ensure_dirs()
    key = generate_api_key("kovara-local", settings.keys_path)
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core"
        ) as client:
            yield client, key


async def test_health_non_richiede_chiave(core_client):
    client, _ = core_client
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_rotte_protette_rifiutano_richieste_anonime(core_client, settings):
    client, _ = core_client
    settings.login_max_failed_attempts = 50  # evita il lockout tra 12 richieste
    for path in ("/status", "/experts", "/tasks", "/events", "/resources", "/keys",
                 "/metrics/series", "/metrics/tasks", "/metrics/summary",
                 "/metrics/benchmarks", "/metrics/backups", "/settings"):
        response = await client.get(path)
        assert response.status_code == 401, path


async def test_chiave_scaduta_dichiara_scadenza_e_non_confonde_il_trasporto(settings, transport):
    """Il 401 deve distinguere 'scaduta' da 'sconosciuta': il 2026-11-25 una chiave scaduta e'
    sembrata un guasto del trasporto HTTPS (401 e poi 429 per 10 minuti)."""
    settings.ensure_dirs()
    settings.login_max_failed_attempts = 50
    scaduta = generate_api_key("kovara-scaduta", settings.keys_path, expires_in=0)
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core"
        ) as client:
            response = await client.get("/status", headers={"X-API-Key": scaduta})
            assert response.status_code == 401
            detail = response.json()["detail"]
            assert "scaduta" in detail, detail
            assert "rigenerare" in detail, detail

            response2 = await client.get("/status", headers={"X-API-Key": "inesistente-xyz"})
            assert response2.status_code == 401
            assert response2.json()["detail"] == "API key sconosciuta"

            response3 = await client.get("/status")
            assert response3.status_code == 401
            assert response3.json()["detail"] == "API key mancante"


async def test_flusso_completo_task(core_client):
    client, key = core_client
    headers = {"X-API-Key": key}

    experts = (await client.get("/experts?refresh=true", headers=headers)).json()["experts"]
    assert experts["general"]["healthy"] is True
    assert experts["general"]["matches"] is True
    # Dal 2026-11-24 Coder e General condividono lo stesso modello: se Coder risulta
    # installato deve anche risultare caricato (nessun esperto 'fantasma'), altrimenti
    # il gate deve marcarlo come non corrispondente.
    assert experts["coder"]["healthy"] is True
    if experts["coder"]["installed"]:
        assert experts["coder"]["matches"] is True, "Coder dichiarato installato ma modello non servito"

    created = (await client.post("/tasks", headers=headers, json={
        "kind": "general", "prompt": "cos'e una frazione", "dedupe_key": "api-1"
    })).json()
    task_id = created["task"]["id"]
    assert created["created"] is True

    duplicate = (await client.post("/tasks", headers=headers, json={
        "kind": "general", "prompt": "cos'e una frazione", "dedupe_key": "api-1"
    })).json()
    assert duplicate["created"] is False
    assert duplicate["task"]["id"] == task_id

    for _ in range(160):
        task = (await client.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
        if task["status"] == "completed":
            break
        await asyncio.sleep(0.05)
    assert task["status"] == "completed"
    assert "frazione" in task["result"]

    listing = (await client.get("/tasks?status=completed", headers=headers)).json()["tasks"]
    assert any(t["id"] == task_id for t in listing)

    events = (await client.get("/events", headers=headers)).json()["events"]
    assert any(e["type"] == "task_completed" for e in events)

    resources = (await client.get("/resources", headers=headers)).json()
    assert resources["snapshot"]["ram_total_mb"] > 0

    status = (await client.get("/status", headers=headers)).json()
    assert status["queue"]["counts"].get("completed", 0) >= 1


async def test_azioni_non_valide_sui_task(core_client):
    client, key = core_client
    headers = {"X-API-Key": key}
    missing = await client.post(f"/tasks/{'inesistente'}/cancel", headers=headers)
    assert missing.status_code == 409


async def test_rate_limit_dopo_troppi_tentativi(core_client):
    client, _ = core_client
    codes = []
    for _ in range(6):
        codes.append((await client.get("/status", headers={"X-API-Key": "sbagliata"})).status_code)
    assert 429 in codes, codes


async def test_payload_invalido_rifiutato(core_client):
    client, key = core_client
    response = await client.post("/tasks", headers={"X-API-Key": key}, json={"kind": "general", "prompt": ""})
    assert response.status_code == 422


async def test_pagina_di_stato_senza_chiave(core_client):
    client, _ = core_client
    r = await client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Command Center" in r.text
    # la pagina non deve contenere dati reali: i contenuti arrivano dopo l'autenticazione
    assert "auth/login" in r.text, "manca il punto di accesso della sessione dashboard"
    # dal 2026-11-25 la credenziale non viene piu' conservata nel browser: qui si verificano
    # le chiamate reali di persistenza, non la parola 'sessionStorage' che compare nel testo
    assert "sessionStorage.setItem" not in r.text, "la pagina non deve persistere credenziali"
    assert "sessionStorage.getItem" not in r.text, "la pagina non deve recuperare chiavi salvate"
    assert "localStorage.setItem" not in r.text, "la pagina non deve persistere credenziali"
    assert "localStorage.getItem" not in r.text, "la pagina non deve recuperare chiavi salvate"


async def test_openapi_dichiara_x_api_key(core_client):
    client, _ = core_client
    schema = (await client.get("/openapi.json")).json()
    schemes = schema["components"]["securitySchemes"]
    assert schemes["XApiKey"]["name"] == "X-API-Key"
    assert schemes["XApiKey"]["in"] == "header"
