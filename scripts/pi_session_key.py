#!/usr/bin/env python3
"""Chiave di sessione Pi per gli strumenti kovara_* (senza esportazioni manuali).

Problema risolto: l'estensione Pi legge KOVARA_API_KEY dall'ambiente del processo Pi.
Se una sessione parte senza quella variabile ogni chiamata fallisce e l'operatore deve
fare un passaggio manuale. L'estensione accetta quindi anche una chiave locale in
`data/kovara-session.key` (0600, cartella gia' esclusa da git), che questo script crea,
controlla e revoca.

    create [--hours 12]     genera la chiave di sessione (revoca la precedente) e la scrive
    status                  dice se il file esiste, se la chiave e' attiva nel Core, quando scade
    check                   prova reale: usa la chiave contro il Core e riporta gli esiti
    revoke                  revoca nel Core e cancella il file
    run -- COMANDO          esegue un comando con KOVARA_API_KEY presa dal file

Il valore in chiaro non viene mai stampato: qui compare solo l'impronta del digesto.
Il file ha permessi 0600 e l'estensione lo rifiuta se i permessi sono piu' larghi.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import stat
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import httpx  # noqa: E402

from core.config import Settings  # noqa: E402
from core.security import (  # noqa: E402
    generate_api_key,
    list_keys,
    revoke_api_key,
    verify_api_key,
)

KEY_NAME = "pi-session"
SESSION_FILE = PROJECT_DIR / "data" / "kovara-session.key"


def _fingerprint(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()[:12]


def _read_session_key() -> str | None:
    if not SESSION_FILE.exists():
        return None
    mode = SESSION_FILE.stat().st_mode & 0o777
    if mode & 0o077:
        print(f"[session-key] permessi {oct(mode)} su {SESSION_FILE}: troppo larghi")
        return None
    value = SESSION_FILE.read_text(encoding="utf-8").strip()
    return value or None


def _write_session_key(plain: str) -> None:
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SESSION_FILE.with_suffix(".tmp")
    tmp.write_text(plain, encoding="utf-8")
    tmp.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 0600
    tmp.replace(SESSION_FILE)


def _human(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else "-"


def cmd_create(args: argparse.Namespace) -> int:
    settings = Settings.load()
    revoked = revoke_api_key(KEY_NAME, settings.keys_path)
    plain = generate_api_key(
        KEY_NAME, settings.keys_path, rotate_existing=True, expires_in=args.hours * 3600.0
    )
    _write_session_key(plain)
    print(
        f"[session-key] creata '{KEY_NAME}' impronta={_fingerprint(plain)} "
        f"valida {args.hours} h (scadenza {_human(time.time() + args.hours * 3600)})"
    )
    print(f"[session-key] file {SESSION_FILE} (permessi 0600, escluso da git)")
    if revoked:
        print(f"[session-key] revocate {revoked} chiavi '{KEY_NAME}' precedenti")
    print("[session-key] l'estensione Pi la usa se KOVARA_API_KEY non e' impostata; "
          "richiede /reload o una nuova sessione Pi")
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    settings = Settings.load()
    keys = [k for k in list_keys(settings.keys_path) if k["name"] == KEY_NAME]
    print(f"[session-key] file: {SESSION_FILE} ({'presente' if SESSION_FILE.exists() else 'assente'})")
    if not keys:
        print(f"[session-key] nessuna chiave '{KEY_NAME}' in {settings.keys_path}")
        return 1
    for k in keys:
        stato = "revocata" if k["revoked"] else ("scaduta" if k["expired"] else "attiva")
        print(
            f"[session-key] '{KEY_NAME}' creata {_human(k['created_at'])} "
            f"scadenza {_human(k.get('expires_at'))} stato={stato}"
        )
    plain = _read_session_key()
    if plain is None:
        print("[session-key] il file della sessione non e' leggibile: gli strumenti kovara_* "
              "restano dipendenti da KOVARA_API_KEY")
        return 1
    nome = verify_api_key(plain, settings.keys_path)
    print(f"[session-key] corrispondenza nel Core: {'sì (' + nome + ')' if nome else 'NO'}")
    return 0 if nome else 1


async def _check() -> int:
    settings = Settings.load()
    plain = _read_session_key()
    if plain is None:
        print("[session-key] nessuna chiave locale da provare")
        return 1
    base, verify = Settings.load().client_targets()[0]
    if os.environ.get("KOVARA_CORE_URL", "").strip():
        base = os.environ["KOVARA_CORE_URL"].strip().rstrip("/")
    timeout = httpx.Timeout(20.0)
    async with httpx.AsyncClient(base_url=base, timeout=timeout, verify=verify) as client:
        print(f"[session-key] trasporto provato: {base}")
        health = await client.get("/health")
        print(f"[session-key] GET /health -> {health.status_code} (non richiede chiave)")
        for method, path in (("GET", "/experts"), ("GET", "/memory/stats")):
            response = await client.request(method, path, headers={"X-API-Key": plain})
            print(f"[session-key] {method} {path} -> {response.status_code} "
                  f"({'accettata' if response.status_code == 200 else 'respinta'})")
            if response.status_code in (401, 429):
                detail = ""
                try:
                    detail = str(response.json().get("detail", ""))
                except Exception:  # noqa: BLE001
                    pass
                print(f"[session-key] motivo dichiarato dal Core: {detail or 'non dichiarato'}")
                print("[session-key] azione: scripts/pi_session_key.py status (scadenza reale) "
                      "e, se scaduta, scripts/pi_session_key.py create --hours 24")
                return 1
    expired = [k for k in list_keys(Settings.load().keys_path) if k["name"] == KEY_NAME]
    for k in expired:
        stato = "revocata" if k["revoked"] else ("SCADUTA" if k["expired"] else "attiva")
        print(f"[session-key] '{KEY_NAME}' nel registro del Core: stato={stato} "
              f"scadenza {_human(k.get('expires_at'))}")
    print("[session-key] nota: questa e' la scadenza reale nel registro; 'status' elenca tutte "
          "le chiavi della sessione")
    return 0


def cmd_check(_args: argparse.Namespace) -> int:
    return asyncio.run(_check())


def cmd_run(args: argparse.Namespace) -> int:
    """Esegue un comando con KOVARA_API_KEY impostata dal file di sessione.

    Il comando viene passato a bash, cosi si possono usare variabili ($KOVARA_API_KEY)
    e virgolette. Esempio:
        pi_session_key.py run -- 'curl -s -H "X-API-Key: $KOVARA_API_KEY" http://127.0.0.1:8082/status'
    """
    plain = _read_session_key()
    if plain is None:
        print("[session-key] nessuna chiave locale: niente da esportare", file=sys.stderr)
        return 1
    command = " ".join(args.cmd)
    if command.startswith("-- "):
        command = command[3:]  # separatore '--' facoltativo
    env = dict(os.environ, KOVARA_API_KEY=plain)
    # Con il Core in HTTPS il certificato autoprodotto va dato come CA ai comandi lanciati da qui.
    # Solo CURL_CA_BUNDLE (curl) + KOVARA_TLS_CA (script KOVARA): NON si esporta SSL_CERT_FILE,
    # perche' sposterebbe il trust di default di ogni processo Python figlio, anche per host
    # indifferenti a KOVARA. I client Python KOVARA derivano il CA da Settings.client_targets().
    ca = Settings.load().tls_ca_file()
    if ca:
        env["CURL_CA_BUNDLE"] = str(ca)
        env["KOVARA_TLS_CA"] = str(ca)
        env.setdefault("KOVARA_BASE_URL", Settings.load().client_targets()[0][0])
    return int(os.spawnvpe(os.P_WAIT, "/bin/bash", ["/bin/bash", "-c", command], env))


def cmd_revoke(_args: argparse.Namespace) -> int:
    settings = Settings.load()
    revoked = revoke_api_key(KEY_NAME, settings.keys_path)
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()
    print(f"[session-key] revocate {revoked} chiavi '{KEY_NAME}'; file di sessione rimosso")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="chiave di sessione Pi per KOVARA")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="genera la chiave di sessione")
    create.add_argument("--hours", type=float, default=12.0, help="validità in ore (default 12)")
    create.set_defaults(func=cmd_create)

    sub.add_parser("status", help="stato di file e chiave").set_defaults(func=cmd_status)
    sub.add_parser("check", help="prova reale della chiave contro il Core").set_defaults(func=cmd_check)
    sub.add_parser("revoke", help="revoca e cancella il file").set_defaults(func=cmd_revoke)

    run = sub.add_parser("run", help="esegui un comando con KOVARA_API_KEY dal file")
    run.add_argument("cmd", nargs=argparse.REMAINDER)
    run.set_defaults(func=cmd_run)

    args = parser.parse_args()
    if getattr(args, "func", None) is cmd_run and not getattr(args, "cmd", None):
        parser.error("run richiede un comando")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
