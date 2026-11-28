"""Test della dashboard (FASE 5, opzione B).

Nessuna chiamata alla Jetson: esperto finto + ASGITransport per le rotte REST e
starlette TestClient per il WebSocket (le code asyncio girano nel loop del portal).
"""

from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest
from starlette.testclient import TestClient

from core.api import CoreRuntime, create_app
from core.dashboard import MAX_OUTGOING, DashboardHub, DashboardSession
from core.security import generate_api_key
from core.web import load_page, static_info


class FakeWebSocket:
    """WebSocket finto: registra i frame inviati, non risponde davvero."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_json(self, frame: dict) -> None:
        self.sent.append(frame)


@pytest.fixture
async def dashboard_core(settings, transport):
    settings.metrics_interval_s = 2.0
    settings.ws_heartbeat_s = 5.0
    settings.ensure_dirs()
    key = generate_api_key("kovara-dash", settings.keys_path)
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core"
        ) as client:
            yield client, key, core, app


async def test_pagina_statica_senza_dati_e_con_asset_locale(dashboard_core):
    client, key, _core, _app = dashboard_core
    response = await client.get("/")
    assert response.status_code == 200
    body = response.text
    assert "Command Center" in body
    assert "/static/chart.umd.min.js" in body
    assert "sessionStorage" in body
    # nessuna credenziale incorporata nella pagina
    assert key not in body
    assert "digest" not in body
    # Chart.js e' servito localmente: nessun riferimento a CDN
    assert "cdn.jsdelivr.net" not in body
    assert "//cdn" not in body


async def test_asset_chartjs_servito_localmente(dashboard_core):
    client, _key, _core, _app = dashboard_core
    response = await client.get("/static/chart.umd.min.js")
    assert response.status_code == 200
    assert len(response.content) > 100_000
    info = static_info()
    assert info["files"]["chart.umd.min.js"]["bytes"] == len(response.content)


async def test_campionatore_scrive_serie_realmente_leggibili(dashboard_core):
    client, key, core, _app = dashboard_core
    headers = {"X-API-Key": key}
    before = (await client.get("/metrics/series?window_s=60", headers=headers)).json()
    assert before["collector_enabled"] is True
    assert before["samples_stored"] >= 1, "il campionatore non ha scritto campioni"
    assert before["points"], "nessun punto nella serie"

    await core.metrics.sample_once()
    after = (await client.get("/metrics/series?window_s=60&points=20", headers=headers)).json()
    point = after["points"][-1]
    for field in ("ts", "cpu_percent", "ram_used_mb", "ram_available_mb", "swap_used_mb", "disk_free_mb"):
        assert field in point, field
    assert point["ram_available_mb"] > 0
    assert after["window_s"] == 60.0


async def test_retentionEliminaSoloCampioniVecchi(dashboard_core):
    client, key, core, _app = dashboard_core
    await core.db.record_event("task_completed", "t-keep", {"nota": "da conservare"})
    old = core.monitor.snapshot().to_dict()
    old["ts"] = time.time() - 90000  # piu' vecchia della retention di test
    await core.db.add_resource_sample(old, source="test")
    fresh = await core.metrics.sample_once()

    window = await core.db.list_resource_samples(since=time.time() - 3600, limit=500)
    assert any(row["ts"] == pytest.approx(fresh["ts"], abs=0.01) for row in window)
    assert all(row["ts"] >= time.time() - 3600 for row in window)

    removed = await core.db.prune_resource_samples(time.time() - 3600)
    assert removed >= 1
    remaining = await core.db.list_resource_samples(since=time.time() - 3600, limit=500)
    assert all(row["ts"] >= time.time() - 3600 for row in remaining)
    # retention non tocca mai task ed eventi
    events = await core.db.list_events(limit=50)
    assert any(e["type"] == "task_completed" and e["task_id"] == "t-keep" for e in events)


async def test_summary_usa_dati_del_task_reale(dashboard_core):
    client, key, core, _app = dashboard_core
    headers = {"X-API-Key": key}
    created = (await client.post("/tasks", headers=headers, json={
        "kind": "general", "prompt": "quanto fa 21 piu 21", "dedupe_key": "dash-1"
    })).json()
    task_id = created["task"]["id"]
    for _ in range(200):
        task = (await client.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
        if task["status"] in ("completed", "failed"):
            break
        await asyncio.sleep(0.05)
    assert task["status"] == "completed"

    series = (await client.get("/metrics/tasks?limit=20", headers=headers)).json()
    entry = next((p for p in series["points"] if p["id"] == task_id), None)
    assert entry is not None, "task completato assente nelle metriche"
    assert entry["elapsed_ms"] and entry["elapsed_ms"] > 0
    assert entry["completion_tokens"] > 0
    assert entry["tokens_per_s"] and entry["tokens_per_s"] > 0

    summary = (await client.get("/metrics/summary", headers=headers)).json()
    assert summary["tasks_finished_analyzed"] >= 1
    assert summary["latency_ms"]["avg"] and summary["latency_ms"]["p50"]
    assert "general" in summary["per_expert"]
    assert summary["per_expert"]["general"]["completed"] >= 1
    assert summary["completion_tokens_per_s_avg"] and summary["completion_tokens_per_s_avg"] > 0
    assert summary["resources"]["samples_stored"] >= 1
    assert summary["resources"]["admitted"] in (True, False)
    assert isinstance(summary["not_measured"], list) and summary["not_measured"], (
        "i dati non misurati vanno dichiarati"
    )
    assert "auth_last_hour" in summary and "ok" in summary["auth_last_hour"]


async def test_settings_non_espongono_segreti(dashboard_core, settings):
    client, key, _core, _app = dashboard_core
    headers = {"X-API-Key": key}
    response = await client.get("/settings", headers=headers)
    assert response.status_code == 200
    text = response.text
    stored = json.loads(settings.keys_path.read_text(encoding="utf-8"))
    digests = {entry.get("digest") for entry in stored.get("keys", [])}
    digests |= {entry.get("hash") for entry in stored.get("keys", [])}
    for digest in digests:
        if digest:
            assert digest not in text, "un digest di chiave e' esposto da /settings"
    body = response.json()
    assert body["keys"]["count"] >= 1
    assert body["core"]["auth_enabled"] is True
    assert body["core"]["jwt"] is False, "il limite JWT va dichiarato, non nascosto"
    assert body["core"]["transport_encryption"] is False
    assert body["thresholds"]["min_free_ram_mb"] > 0
    assert body["dashboard"]["max_clients"] >= 1
    assert any("llama" in e["base_url"] or "fake" in e["base_url"] for e in body["experts"])


async def test_hub_distribuisce_eventi_e_scarta_oltre_il_limite(settings):
    hub = DashboardHub(max_clients=2, max_queue=3)
    client_id, queue = hub.attach()
    await hub.note_event({"type": "task_completed", "task_id": "t1", "ts": 1.0, "data": {"x": 1}})
    frame = queue.get_nowait()
    assert frame["type"] == "event"
    assert frame["data"]["event_type"] == "task_completed"
    assert frame["data"]["task_id"] == "t1"

    hub.note_resources({"ts": 2.0, "ram_available_mb": 400})
    assert queue.get_nowait()["type"] == "resources"

    for i in range(10):  # coda limitata: i frame vecchi si perdono, la RAM no
        await hub.note_event({"type": "task_started", "task_id": f"t{i}", "ts": 3.0, "data": {}})
    assert queue.qsize() == 3
    assert hub.dropped_frames >= 7, "lo scarto di frame va contato, non nascosto"

    hub.detach(client_id)
    with pytest.raises(RuntimeError):
        first, _q1 = hub.attach()
        second, _q2 = hub.attach()
        hub.attach()  # max_clients = 2
    assert hub.clients == 2
    hub.detach(first)
    hub.detach(second)


async def test_sessione_un_solo_scrivente_e_coda_limitata(settings):
    hub = DashboardHub(max_clients=1, max_queue=5)
    ws = FakeWebSocket()
    session = DashboardSession(ws, hub, settings, principal="kovara-dash", source="test")
    info = await session.start()
    assert info["client_id"]
    assert hub.clients == 1

    for i in range(MAX_OUTGOING + 25):
        session._push({"type": "ping", "n": i})
    assert session.dropped_outgoing >= 25
    assert session.out.qsize() == MAX_OUTGOING

    await session.close()
    assert hub.clients == 0
    assert session._tasks == []


async def test_pagina_caricata_e_messa_in_cache():
    first = load_page()
    again = load_page()
    assert first == again
    assert "KOVARA" in first
    info = static_info()
    assert info["files"]["dashboard.html"]["bytes"] == len(first.encode("utf-8"))


# ---------------- WebSocket reale (TestClient + portal asyncio) ----------------

def _client_for(settings, transport):
    settings.ensure_dirs()
    key = generate_api_key("kovara-ws", settings.keys_path)
    settings.metrics_interval_s = 2.0
    settings.ws_heartbeat_s = 5.0
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    return TestClient(app), key


def _read_until(ws, wanted: str, limit: int = 12) -> dict:
    """I frame live arrivano in ordine non garantito: leggo fino a quello cercato."""
    seen = []
    for _ in range(limit):
        frame = ws.receive_json()
        seen.append(frame.get("type"))
        if frame.get("type") == wanted:
            return frame
    raise AssertionError(f"frame {wanted} non arrivato; visti: {seen}")


def test_ws_rifiuta_chiave_non_valida(settings, transport):
    client, _key = _client_for(settings, transport)
    with client:  # lifespan attivo: hub, coda e campionatore girano nel portal
        with client.websocket_connect("/ws/live") as ws:
            ws.send_json({"action": "auth", "api_key": "chiave-sbagliata"})
            frame = ws.receive_json()
            assert frame["type"] == "auth_error"
            assert "API key" in frame["detail"]


def test_ws_autenticato_porta_snapshot_e_risponde_alle_richieste(settings, transport):
    client, key = _client_for(settings, transport)
    with client:
        with client.websocket_connect("/ws/live") as ws:
            ws.send_json({"action": "auth", "api_key": key})
            welcome = ws.receive_json()
            assert welcome["type"] == "welcome"
            assert welcome["principal"] == "kovara-ws"

            snapshot = _read_until(ws, "snapshot")
            assert snapshot["data"]["status"]["queue"]["workers"] >= 1
            assert "experts" in snapshot["data"]["status"]
            assert snapshot["data"]["summary"]["collector"]["enabled"] is True
            assert snapshot["data"]["series"]["points"]

            ws.send_json({"action": "ping", "ts": 123.4})
            frame = _read_until(ws, "pong")
            assert frame["client_ts"] == 123.4

            # il Core spinge i campioni di risorse senza che il client li chieda
            pushed = _read_until(ws, "resources", limit=30)
            assert pushed["data"]["ram_available_mb"] > 0

            ws.send_json({"action": "stats"})
            hub_frame = _read_until(ws, "hub")
            assert hub_frame["data"]["clients"] == 1

            ws.send_json({"action": "robba-non-nota"})
            error = _read_until(ws, "error")
            assert "non nota" in error["detail"]


def test_ws_evento_di_task_arriva_al_client(settings, transport):
    client, key = _client_for(settings, transport)
    with client:
        with client.websocket_connect("/ws/live") as ws:
            ws.send_json({"action": "auth", "api_key": key})
            ws.receive_json()  # welcome
            _read_until(ws, "snapshot")
            created = post_json(client, "/tasks", key, {
                "kind": "general", "prompt": "ciao", "dedupe_key": "ws-1"
            })
            assert created["created"] is True
            event_types: list[str] = []
            for _ in range(60):
                frame = ws.receive_json()
                if frame.get("type") == "event":
                    event_types.append(frame["data"]["event_type"])
                    if frame["data"]["event_type"] == "task_completed":
                        break
            assert "task_completed" in event_types, f"eventi visti: {event_types}"
            assert "task_created" in event_types or "task_queued" in event_types


def post_json(client, path: str, key: str, payload: dict) -> dict:
    """POST reale verso lo stesso Core del WebSocket."""
    request = client.build_request("POST", path, headers={"X-API-Key": key}, json=payload)
    response = client.send(request)
    assert response.status_code == 200, response.text
    return response.json()
