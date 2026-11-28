"""Test delle sessioni dashboard (JWT) e del trasporto dichiarato.

Criterio §29 n.12: l'operatore ha scelto HTTPS/WSS + JWT con login e sessioni (2026-11-25).
Qui e' verificata la parte JWT: emissione, verifica, scadenza, manomissione, alg=none,
revoca, throttle sui tentativi di login, e uso reale sulle rotte protette e sul WebSocket.
"""

import asyncio
import time

import httpx
import jwt as pyjwt
import pytest
from starlette.testclient import TestClient

from core.api import CoreRuntime, create_app
from core.auth_jwt import (
    RevocationList, issue_session, load_or_create_secret, verify_session,
)
from core.security import generate_api_key


# ---------------- livello unitario ----------------

def test_secret_generato_con_permessi_0600_e_riusato(tmp_path):
    path = tmp_path / "data" / "jwt.secret"
    first = load_or_create_secret(path)
    assert len(first) >= 32
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    second = load_or_create_secret(path)
    assert first == second, "il secret esistente va riusato: le sessioni in corso non muoiono"


def test_sessione_valida_e_scadenza():
    secret = "s" * 48
    token, claims = issue_session(secret, "kovara-local", ttl_s=120)
    checked = verify_session(token, secret)
    assert checked is not None
    assert checked.principal == "kovara-local"
    assert checked.jti == claims.jti
    assert "metrics" in checked.scope
    assert checked.expires_at - checked.issued_at == pytest.approx(120.0, abs=1.0)
    public = checked.public()
    assert public["expires_in_s"] > 100
    # nessuna informazione di firma nell'oggetto pubblico
    assert "secret" not in str(public)
    assert token not in str(public)


def test_token_scaduto_rifiutato():
    secret = "s" * 48
    token, _ = issue_session(secret, "kovara-local", ttl_s=-5)  # gia' scaduto alla nascita
    assert verify_session(token, secret) is None


def test_token_manomesso_rifiutato():
    secret = "s" * 48
    token, claims = issue_session(secret, "kovara-local", ttl_s=300)
    header, payload, signature = token.split(".")
    tampered_payload = payload[:-2] + ("AA" if payload[-2:] != "AA" else "BB")
    assert verify_session(f"{header}.{tampered_payload}.{signature}", secret) is None
    # firmato con un altro secret: stesso algoritmo, firma diversa
    other_token, _ = issue_session("t" * 48, "kovara-local", ttl_s=300)
    assert verify_session(other_token, secret) is None


def test_alg_none_e_altri_algoritmi_rifiutati():
    secret = "s" * 64  # 64 byte: HS512 non emette avvisi su chiavi corte
    payload = {
        "sub": "attaccante", "jti": "x" * 24, "iat": time.time(),
        "exp": time.time() + 600, "iss": "kovara-core", "kind": "kovara-dashboard-session",
        "scope": ["dashboard"],
    }
    unverified = pyjwt.encode(payload, None, algorithm="none")
    assert verify_session(unverified, secret) is None
    hs512 = pyjwt.encode(payload, secret, algorithm="HS512")
    assert verify_session(hs512, secret) is None
    # issuer diverso: stesso secret, altro uso
    other_issuer, _ = issue_session(secret, "kovara-local", ttl_s=300, issuer="altro-servizio")
    assert verify_session(other_issuer, secret) is None


def test_revoca_fino_alla_scadenza_e_poi_sparisce():
    secret = "s" * 48
    token, claims = issue_session(secret, "kovara-local", ttl_s=300)
    revoked = RevocationList()
    assert verify_session(token, secret, revoked=revoked) is not None
    revoked.revoke(claims.jti, claims.expires_at)
    assert verify_session(token, secret, revoked=revoked) is None
    assert len(revoked) == 1
    expired_token, expired_claims = issue_session(secret, "kovara-local", ttl_s=-1)
    revoked.revoke(expired_claims.jti, expired_claims.expires_at)
    assert len(revoked) == 1, "le revoche scadute vengono pulite: niente accumulo"
    assert verify_session(expired_token, secret, revoked=revoked) is None


def test_secret_corto_rifiutato():
    with pytest.raises(Exception):
        issue_session("corto", "chiunque")


# ---------------- livello API ----------------

@pytest.fixture
async def jwt_client(settings, transport):
    settings.jwt_enabled = True
    settings.jwt_ttl_s = 300
    settings.login_max_failed_attempts = 3
    settings.login_lockout_seconds = 60
    settings.ensure_dirs()
    key = generate_api_key("kovara-local", settings.keys_path)
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core"
        ) as client:
            yield client, key, core


async def test_login_emette_una_sessione_usabile_sulle_rotte_protette(jwt_client, settings):
    client, key, core = jwt_client
    response = await client.post("/auth/login", json={"api_key": key})
    assert response.status_code == 200, response.text
    body = response.json()
    token = body["token"]
    assert body["token_type"] == "bearer"
    assert body["session"]["principal"] == "kovara-local"
    assert body["session"]["expires_in_s"] > 200
    assert body["transport"]["scheme"] == "http"  # TLS non attivo in questo test

    headers = {"Authorization": f"Bearer {token}"}
    status = await client.get("/status", headers=headers)
    assert status.status_code == 200, "la sessione Bearer deve bastare"
    settings_body = await client.get("/settings", headers=headers)
    assert settings_body.status_code == 200
    core_block = settings_body.json()["core"]
    assert core_block["jwt"] is True
    assert core_block["jwt_ttl_s"] == 300
    assert core_block["transport_encryption"] is False
    assert core_block["jwt_secret_present"] is True

    session = (await client.get("/auth/session", headers=headers)).json()
    assert session["mode"] == "jwt"
    assert session["session"]["scope"]

    # la API key continua a funzionare per i client macchina
    with_key = await client.get("/status", headers={"X-API-Key": key})
    assert with_key.status_code == 200

    # senza credenziali si resta fuori
    anonymous = await client.get("/status")
    assert anonymous.status_code == 401

    # la sessione emessa non deve essere finita nei log in chiaro
    log_text = settings.log_path.read_text(encoding="utf-8") if settings.log_path.exists() else ""
    assert token not in log_text, "il token non va nei log"


async def test_login_con_chiave_invalida_e_throttle(jwt_client):
    client, _, _ = jwt_client
    for _ in range(3):
        response = await client.post("/auth/login", json={"api_key": "non-una-chiave-valida"})
        assert response.status_code == 401
    blocked = await client.post("/auth/login", json={"api_key": "non-una-chiave-valida"})
    assert blocked.status_code == 429, "i tentativi di login sono limitati come le API key"


async def test_logout_revoca_e_il_token_diventa_invalido(jwt_client):
    client, key, core = jwt_client
    token = (await client.post("/auth/login", json={"api_key": key})).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/status", headers=headers)).status_code == 200

    logout = await client.post("/auth/logout", headers=headers)
    assert logout.status_code == 200
    body = logout.json()
    assert body["revoked"] is True
    assert body["revoked_sessions"] == 1

    after = await client.get("/status", headers=headers)
    assert after.status_code == 401, "una sessione revocata non deve piu' funzionare"

    # logout chiamato con API key: dichiarato, non finguto
    with_key = await client.post("/auth/logout", headers={"X-API-Key": key})
    assert with_key.status_code == 200
    assert with_key.json()["revoked"] is False
    assert "API key" in with_key.json()["detail"]


async def test_token_scaduto_o_manomesso_rifiutato_dalle_rotte(jwt_client, settings):
    client, _, core = jwt_client
    expired, _ = issue_session(core.jwt_secret, "kovara-local", ttl_s=-10,
                               issuer=settings.jwt_issuer)
    response = await client.get("/status", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401

    header, payload, signature = expired.split(".")
    forged = pyjwt.encode(
        {"sub": "qualcuno", "jti": "y" * 24, "iat": time.time(), "exp": time.time() + 600,
         "iss": settings.jwt_issuer, "kind": "kovara-dashboard-session", "scope": ["dashboard"]},
        "un-altro-secret-bastantemente-lungo-per-firmare", algorithm="HS256",
    )
    assert (await client.get("/status", headers={"Authorization": f"Bearer {forged}"})).status_code == 401
    assert (await client.get("/status", headers={"Authorization": "Bearer non.un.token"})).status_code == 401


async def test_login_rifiutato_quando_jwt_non_abilitato(settings, transport):
    settings.jwt_enabled = False
    settings.ensure_dirs()
    key = generate_api_key("kovara-local", settings.keys_path)
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core"
        ) as client:
            response = await client.post("/auth/login", json={"api_key": key})
            assert response.status_code == 503
            assert "KOVARA_JWT_ENABLED" in response.json()["detail"]
            settings_body = (await client.get(
                "/settings", headers={"X-API-Key": key})).json()["core"]
            assert settings_body["jwt"] is False
            assert settings_body["jwt_ttl_s"] == settings.jwt_ttl_s


async def test_ws_accetta_la_sessione_jwt(jwt_client_sync):
    client, key = jwt_client_sync
    token = client.post("/auth/login", json={"api_key": key}).json()["token"]
    with client.websocket_connect("/ws/live") as ws:
        ws.send_json({"action": "auth", "token": token})
        frame = ws.receive_json()
        assert frame["type"] == "welcome", frame
        assert frame["principal"].startswith("session:")
        assert frame["heartbeat_s"] > 0


@pytest.fixture
def jwt_client_sync(settings, transport):
    """TestClient (sync) serve per il WebSocket reale sull'app."""
    settings.jwt_enabled = True
    settings.jwt_ttl_s = 300
    settings.ensure_dirs()
    key = generate_api_key("kovara-local", settings.keys_path)
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    with TestClient(app) as client:
        yield client, key


async def test_ws_con_api_key_continua_a_funzionare(jwt_client_sync):
    client, key = jwt_client_sync
    with client.websocket_connect("/ws/live") as ws:
        ws.send_json({"action": "auth", "api_key": key})
        frame = ws.receive_json()
        assert frame["type"] == "welcome"
        assert frame["principal"] == "kovara-local"
