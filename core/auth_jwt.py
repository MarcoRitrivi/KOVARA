"""Sessioni dashboard con token JWT (criterio §29 n.12, deciso dall'operatore 2026-11-25).

Come funziona qui, e perche' cosi':

- La dashboard (browser) fa `POST /auth/login` con la API key e riceve un **token di sessione
  breve** (default 900 s). Da quel momento il browser usa `Authorization: Bearer <token>`:
  la API key non resta in memoria nel client e non viene riemessa a ogni richiesta.
- Le API key restano il metodo degli **client macchina** (estensione Pi, script): un processo
  locale non ha bisogno di una sessione browser.
- Niente refresh token e niente OAuth: un solo token breve, con revoca in memoria.
- Il secret di firma e' un file 0600 generato localmente (`data/jwt.secret`): non e' in git,
  non finisce nei backup, non viene mai registrato nei log.
- Il token e' firmato HMAC-SHA256 (HS256). L'algoritmo e' fissato alla verifica: un token
  `alg=none` o con un altro algoritmo viene **rifiutato**, non accettato.
- La revoca (`jti`) vive in memoria: al riavvio del Core le sessioni in corso restano valide
  fino alla scadenza. Limite dichiarato: non c'e' una lista di revoche persistente.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Any

import jwt as pyjwt

ALGORITHM = "HS256"
KIND = "kovara-dashboard-session"


class JwtSecretError(RuntimeError):
    pass


@dataclass
class SessionClaims:
    """Claim verificati di una sessione dashboard."""

    jti: str
    principal: str
    scope: list[str]
    issued_at: float
    expires_at: float
    issuer: str

    @property
    def remaining_s(self) -> float:
        return max(0.0, self.expires_at - time.time())

    def public(self) -> dict[str, Any]:
        """Descrizione utilizzabile in una risposta: nessun materiale di firma."""
        return {
            "jti": self.jti,
            "principal": self.principal,
            "scope": self.scope,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "expires_in_s": round(self.remaining_s, 1),
            "issuer": self.issuer,
            "algorithm": ALGORITHM,
        }


def load_or_create_secret(path: Any) -> str:
    """Legge il secret di firma o lo genera (48 byte url-safe), con permessi 0600.

    Idempotente: se il file esiste viene riusato (le sessioni in corso sopravvivono a un
    riavvio del processo). Se il file e' vuoto o illeggibile viene sostituito con uno nuovo.
    """
    path = path  # Path
    if path.exists():
        try:
            existing = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise JwtSecretError(f"secret JWT non leggibile: {exc}") from exc
        if len(existing) >= 32:
            return existing
    secret = secrets.token_urlsafe(48)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secret, encoding="utf-8")
    path.chmod(0o600)  # secrets: mai leggibile da altri utenti
    return secret


def issue_session(
    secret: str,
    principal: str,
    ttl_s: int = 900,
    issuer: str = "kovara-core",
    scope: list[str] | None = None,
) -> tuple[str, SessionClaims]:
    """Crea un token di sessione. Ritorna (token, claim) cosi' chi risponde non deve riparsarlo."""
    if not secret or len(secret) < 32:
        raise JwtSecretError("secret JWT troppo corto: generarlo con load_or_create_secret")
    now = time.time()
    jti = secrets.token_hex(12)
    claims = SessionClaims(
        jti=jti,
        principal=principal,
        scope=scope or ["dashboard", "metrics", "events", "tasks", "status", "settings"],
        issued_at=now,
        expires_at=now + float(ttl_s),
        issuer=issuer,
    )
    payload = {
        "sub": claims.principal,
        "jti": claims.jti,
        "iat": claims.issued_at,
        "nbf": claims.issued_at,
        "exp": claims.expires_at,
        "iss": claims.issuer,
        "kind": KIND,
        "scope": claims.scope,
    }
    token = pyjwt.encode(payload, secret, algorithm=ALGORITHM)
    return token, claims


def verify_session(
    token: str | None,
    secret: str,
    issuer: str = "kovara-core",
    revoked: "RevocationList | None" = None,
) -> SessionClaims | None:
    """Verifica firma, scadenze, issuer, `kind` e revoca. Non valido -> None (mai eccezioni).

    `algorithms=[HS256]` e' esplicito: PyJWT rigetta `alg=none` e gli altri algoritmi.
    """
    if not token or not secret:
        return None
    try:
        payload = pyjwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            issuer=issuer,
            options={"require": ["exp", "iat", "jti", "sub"], "verify_nbf": True},
        )
    except pyjwt.InvalidTokenError:
        # qui dentro ci sono firma invalida, scadenza, issuer sbagliato, claim mancanti
        return None
    if payload.get("kind") != KIND:
        return None  # un token firmato con lo stesso secret ma per un altro uso
    jti = str(payload.get("jti") or "")
    if not jti:
        return None
    if revoked is not None and revoked.is_revoked(jti):
        return None
    try:
        return SessionClaims(
            jti=jti,
            principal=str(payload.get("sub") or ""),
            scope=[str(s) for s in payload.get("scope") or []],
            issued_at=float(payload.get("iat") or 0.0),
            expires_at=float(payload.get("exp") or 0.0),
            issuer=str(payload.get("iss") or issuer),
        )
    except (TypeError, ValueError):
        return None


class RevocationList:
    """jti revocati, in memoria, con pulizia automatica alla scadenza.

    Perche' in memoria: la revoca serve a rendere inutile un token rubato mentre il Core gira.
    Persistere le revoche vorrebbe un'altra tabella e un'altra policy; qui il limite e'
    dichiarato: dopo un riavvio le sessioni restano valide fino a `exp` (default 900 s).
    """

    def __init__(self) -> None:
        self._expires: dict[str, float] = {}

    def revoke(self, jti: str, expires_at: float) -> None:
        if not jti:
            return
        self._expires[jti] = expires_at

    def is_revoked(self, jti: str) -> bool:
        expires_at = self._expires.get(jti)
        if expires_at is None:
            return False
        if expires_at <= time.time():
            self._expires.pop(jti, None)  # scaduto: niente accumulo
            return False
        return True

    def __len__(self) -> int:
        self._purge()
        return len(self._expires)

    def _purge(self) -> None:
        now = time.time()
        for jti in [k for k, v in self._expires.items() if v <= now]:
            self._expires.pop(jti, None)
