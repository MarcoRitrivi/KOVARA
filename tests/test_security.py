"""Test sicurezza: generazione, verifica, rotazione, revoca, throttle, redazione."""

from pathlib import Path

import pytest

from core.db import Database
from core.logging_setup import redact
from core.security import (
    AuthThrottle,
    classify_key_rejection,
    generate_api_key,
    list_keys,
    revoke_api_key,
    verify_api_key,
)


@pytest.fixture
def keys_path(tmp_path: Path) -> Path:
    return tmp_path / "api_keys.json"


def test_verifica_con_chiave_valida(keys_path: Path):
    plain = generate_api_key("kovara-local", keys_path)
    assert verify_api_key(plain, keys_path) == "kovara-local"


def test_chiave_errata_o_assente(keys_path: Path):
    generate_api_key("kovara-local", keys_path)
    assert verify_api_key("non-una-chiave", keys_path) is None
    assert verify_api_key(None, keys_path) is None


def test_il_file_non_contiene_il_valore_in_chiave(keys_path: Path):
    plain = generate_api_key("kovara-local", keys_path)
    content = keys_path.read_text(encoding="utf-8")
    assert plain not in content
    assert "digest" in content


def test_permessi_0600(keys_path: Path):
    generate_api_key("kovara-local", keys_path)
    mode = keys_path.stat().st_mode & 0o777
    assert mode == 0o600


def test_chiave_scaduta_non_accettata(keys_path: Path):
    """Le chiavi di sessione Pi hanno una scadenza: dopo non sono piu' valide."""
    scaduta = generate_api_key("pi-session", keys_path, expires_in=0)
    valida = generate_api_key("kovara-local", keys_path, expires_in=3600)
    assert verify_api_key(scaduta, keys_path) is None
    assert verify_api_key(valida, keys_path) == "kovara-local"


def test_motivo_della_respinta_dichiara_la_scadenza(keys_path: Path):
    """Un 401 deve dire cosa correggere: 'scaduta' e 'sconosciuta' sono azioni diverse.

    Misurato il 2026-11-25: una chiave di sessione scaduta alle 10:33 produceva un 401 generico
    e poi 429 (throttle), facendo sembrare rotto il trasporto HTTPS. Il motivo reale era la
    scadenza della credenziale.
    """
    scaduta = generate_api_key("pi-session", keys_path, expires_in=0)
    sconosciuta = "non-registrata-1234567890"
    revocata = generate_api_key("kovara-smoke-classify", keys_path)
    valida = generate_api_key("kovara-local", keys_path, expires_in=3600)
    revoke_api_key("kovara-smoke-classify", keys_path)

    assert "scaduta" in classify_key_rejection(scaduta, keys_path)
    assert "rigenerare" in classify_key_rejection(scaduta, keys_path)
    assert classify_key_rejection(sconosciuta, keys_path) == "API key sconosciuta"
    assert classify_key_rejection(None, keys_path) == "API key mancante"
    assert classify_key_rejection("", keys_path) == "API key mancante"
    assert classify_key_rejection(revocata, keys_path) == "API key revocata"
    # una chiave valida non deve risultare respinta: sarebbe una incongruenza silenziosa
    assert classify_key_rejection(valida, keys_path).startswith("API key valida")


def test_list_keys_riporta_scadenza_e_stato(keys_path: Path):
    generate_api_key("pi-session", keys_path, expires_in=3600)
    generate_api_key("kovara-local", keys_path)
    by_name = {k["name"]: k for k in list_keys(keys_path)}
    assert by_name["pi-session"]["expires_at"] is not None
    assert not by_name["pi-session"]["expired"]
    assert by_name["kovara-local"]["expires_at"] is None
    assert not by_name["kovara-local"]["expired"]


def test_revoce_chiave_temporanea_senza_toccare_le_altre(keys_path: Path):
    """La chiave di una prova non resta valida: revoke colpisce solo il suo nome."""
    persistente = generate_api_key("kovara-extension", keys_path)
    temporanea = generate_api_key("kovara-smoke-171234", keys_path)

    assert revoke_api_key("kovara-smoke-171234", keys_path) == 1
    assert verify_api_key(temporanea, keys_path) is None
    assert verify_api_key(persistente, keys_path) == "kovara-extension"
    assert revoke_api_key("kovara-smoke-171234", keys_path) == 0  # idempotente
    assert revoke_api_key("nome-inesistente", keys_path) == 0

    names = {k["name"]: k for k in list_keys(keys_path)}
    assert names["kovara-smoke-171234"]["revoked"] is True
    assert names["kovara-extension"]["revoked"] is False


def test_dupricato_bloccato_e_rotazione_consentita(keys_path: Path):
    generate_api_key("kovara-local", keys_path)
    with pytest.raises(ValueError):
        generate_api_key("kovara-local", keys_path)
    nuova = generate_api_key("kovara-local", keys_path, rotate_existing=True)
    assert verify_api_key(nuova, keys_path) == "kovara-local"
    assert len(list_keys(keys_path)) == 2


def test_redazione_nei_log():
    dirty = "richiesta con api_key=abc123def456 e password=pippo123"
    clean = redact(dirty)
    assert "abc123def456" not in clean
    assert "pippo123" not in clean
    assert "***REDATTO***" in clean


async def test_throttle_blocca_troppi_tentativi(tmp_path: Path):
    db = Database(tmp_path / "test.db")
    await db.open()
    throttle = AuthThrottle(db, max_failed=3, window_seconds=600)
    principal = "anonymous:127.0.0.1"
    assert not await throttle.is_blocked(principal)
    for _ in range(3):
        await throttle.record(principal, False, "127.0.0.1")
    assert await throttle.is_blocked(principal)
    await throttle.record(principal, True, "127.0.0.1")
    await db.close()
