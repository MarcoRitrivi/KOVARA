"""Sicurezza (master plan §10.3 e §18).

- API key generate con secrets.token_urlsafe
- memorizzate solo come digesto SHA-256, file 0600
- confronto in tempo costante
- blocco tentativi (rate limit) su database
- redazione dei segreti applicata anche qui, per gli errori prodotti dal Core

Il JWT per gli utenti della dashboard è rinviato alla Fase 5 (dashboard):
non è implementato e non va dichiarato funzionante.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from .logging_setup import redact


@dataclass
class KeyRecord:
    name: str
    digest: str
    created_at: float
    revoked: bool = False


def _digest(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def _load(path: Path) -> dict:
    if not path.exists():
        return {"keys": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 0600
    tmp.replace(path)
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def generate_api_key(
    name: str,
    path: Path,
    rotate_existing: bool = False,
    expires_in: float | None = None,
) -> str:
    """Genera una API key e restituisce il valore in chiaro una sola volta.
    Se una chiave con lo stesso nome esiste già, viene revocata (rotazione)
    soltanto con rotate_existing=True.

    expires_in (secondi): la chiave scade da sola. Usato da scripts/pi_session_key.py
    per le chiavi di sessione Pi, cosi una chiave locale non resta valida a tempo
    indefinito. Senza expires_in la chiave non scade (comportamento precedente).
    """
    data = _load(path)
    for record in data["keys"]:
        if record["name"] == name and not record.get("revoked"):
            if not rotate_existing:
                raise ValueError(f"API key '{name}' già presente (usa rotazione esplicita)")
            record["revoked"] = True
    plain = secrets.token_urlsafe(32)
    record = {"name": name, "digest": _digest(plain), "created_at": time.time(), "revoked": False}
    if expires_in is not None:
        record["expires_at"] = time.time() + float(expires_in)
    data["keys"].append(record)
    _save(path, data)
    return plain


def revoke_api_key(name: str, path: Path) -> int:
    """Revoca le chiavi attive con il nome dato. Restituisce quante ne sono state revocate.

    Usato dagli strumenti di verifica: una chiave temporanea creata per una prova non resta
    valida. Il valore in chiaro non viene mai letto ne' restituito: nel file c'e' solo il digesto.
    """
    data = _load(path)
    revoked = 0
    for record in data["keys"]:
        if record["name"] == name and not record.get("revoked"):
            record["revoked"] = True
            record["revoked_at"] = time.time()
            revoked += 1
    if revoked:
        _save(path, data)
    return revoked


def _expired(record: dict, now: float | None = None) -> bool:
    expires_at = record.get("expires_at")
    return expires_at is not None and (now or time.time()) > float(expires_at)


def list_keys(path: Path) -> list[dict]:
    data = _load(path)
    return [
        {
            "name": k["name"],
            "created_at": k["created_at"],
            "revoked": bool(k.get("revoked")),
            "expires_at": k.get("expires_at"),
            "expired": _expired(k),
        }
        for k in data["keys"]
    ]


def verify_api_key(plain: str | None, path: Path) -> str | None:
    """Restituisce il nome della chiave corrispondente, altrimenti None.
    Una chiave scaduta (expires_at nel passato) non e' accettata."""
    if not plain:
        return None
    data = _load(path)
    target = _digest(plain)
    now = time.time()
    for record in data["keys"]:
        if record.get("revoked") or _expired(record, now):
            continue
        if hmac.compare_digest(record["digest"], target):
            return record["name"]
    return None


def classify_key_rejection(plain: str | None, path: Path, now: float | None = None) -> str:
    """Perche' questa credenziale e' stata respinta, in modo operabile.

    Serve perche' un 401 generico ('API key mancante o non valida') non dice se il problema e'
    una chiave scaduta: misurato il 2026-11-25, una chiave di sessione scaduta alle 10:33 ha
    prodotto 401 e poi 429 (throttle) per 10 minuti, facendo sembrare rotto il trasporto HTTPS.
    Non espone materiale di firma: parla della credenziale presentata da chi chiede.
    """
    if not plain:
        return "API key mancante"
    data = _load(path)
    target = _digest(plain)
    current = now or time.time()
    for record in data["keys"]:
        if not hmac.compare_digest(record["digest"], target):
            continue
        if record.get("revoked"):
            return "API key revocata"
        if _expired(record, current):
            return (
                "API key scaduta il "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(float(record['expires_at'])))}: "
                "rigenerare con scripts/pi_session_key.py create"
            )
        return "API key valida ma non accettata (incongruenza interna)"
    return "API key sconosciuta"


class AuthThrottle:
    """Limita i tentativi di autenticazione falliti (master plan §15.2).

    Accetta un oggetto con attributi login_max_failed_attempts e
    login_lockout_seconds (Settings) cosi i limiti restano modificabili a
    runtime senza ricostruire il Core.
    """

    def __init__(self, db: object | None, settings: object | None = None,
                 max_failed: int = 5, window_seconds: int = 600) -> None:
        self.db = db
        self.settings = settings
        self._max_failed = max_failed
        self._window_seconds = window_seconds

    @property
    def max_failed(self) -> int:
        return int(getattr(self.settings, "login_max_failed_attempts", self._max_failed))

    @property
    def window_seconds(self) -> int:
        return int(getattr(self.settings, "login_lockout_seconds", self._window_seconds))

    async def is_blocked(self, principal: str) -> bool:
        if self.db is None:
            return False
        failed = await self.db.failed_attempts(principal, self.window_seconds)
        return failed >= self.max_failed

    async def record(self, principal: str, ok: bool, source: str | None = None) -> None:
        if self.db is None:
            return
        await self.db.record_auth_attempt(principal, source, ok)


def redact_error(exc: Exception) -> str:
    return redact(f"{type(exc).__name__}: {exc}")
