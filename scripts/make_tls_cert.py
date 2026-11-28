#!/usr/bin/env python3
"""Genera il certificato TLS autoprodotto per il Core (criterio §29 n.12, HTTPS/WSS).

Perche' autoprodotto: il Core serve la LAN privata 192.168.1.0/24, non un dominio pubblico.
Non c'e' una CA esterna da pagare ne' un dominio da validare. Il prezzo e' dichiarato: il
certificato e' **self-signed**, quindi ogni client deve fidarsi esplicitamente di questo
certificato (trust on first use) invece di riceverlo da una CA riconosciuta.

Cosa fa davvero (nessuna libreria nuova): invoca `openssl` (OpenSSL 3.5.7 su questo host) e
scrive `data/tls/kovara-lan.key` (permessi 0600) e `data/tls/kovara-lan.crt`.

Uso:
    .venv/bin/python scripts/make_tls_cert.py                    # usa host e LAN rilevati
    .venv/bin/python scripts/make_tls_cert.py --days 365
    .venv/bin/python scripts/make_tls_cert.py --force            # sostituisci quello esistente
    .venv/bin/python scripts/make_tls_cert.py --extra-names ko.local --ips 192.168.1.50

Dopo la generazione il Core va avviato con TLS (vedi scripts/core_launcher.py) e i client
vanno configurati con il certificato come CA:
    curl --cacert data/tls/kovara-lan.crt https://127.0.0.1:8082/health
    NODE_EXTRA_CA_CERTS=/home/marco/KOVARA/data/tls/kovara-lan.crt  (estensione Pi / Node)
    browser: importa kovara-lan.crt come autorita' di certificazione fidata
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import re
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import Settings  # noqa: E402


def run(command: list[str]) -> str:
    completed = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if completed.returncode != 0:
        raise SystemExit(f"openssl fallito: {completed.stderr.strip() or completed.stdout.strip()}")
    return completed.stdout


def detect_name() -> str:
    name = socket.gethostname().split(".")[0]
    return name or "kovara-local"


def detect_lan_ip() -> str | None:
    """IP LAN reale, senza traffico verso l'esterno: apre un UDP socket 'connesso' alla LAN."""
    import socket as s

    for candidate in ("192.168.1.1", "10.0.0.1", "172.16.0.1"):
        try:
            with s.socket(s.AF_INET, s.SOCK_DGRAM) as sock:
                sock.connect((candidate, 1))
                ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            continue
    try:
        for info in s.getaddrinfo(socket.gethostname(), None, s.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return None


def fingerprint(cert_path: Path) -> str:
    out = run(["openssl", "x509", "-in", str(cert_path), "-fingerprint", "-sha256", "-noout"])
    match = re.search(r"([0-9A-Fa-f:]{95,})", out)
    return match.group(1) if match else out.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Certificato TLS self-signed per KOVARA Core")
    parser.add_argument("--days", type=int, default=825, help="validita' (default 825 giorni)")
    parser.add_argument("--extra-names", nargs="*", default=[], help="nomi DNS aggiuntivi")
    parser.add_argument("--ips", nargs="*", default=[], help="IP aggiuntivi")
    parser.add_argument("--force", action="store_true", help="sovrascrive un certificato esistente")
    parser.add_argument("--no-backup", action="store_true", help="non conservare la copia del .crt sostituito")
    args = parser.parse_args()

    settings = Settings.load()
    tls_dir = settings.tls_cert_file.parent
    key_path = settings.tls_key_file
    cert_path = settings.tls_cert_file

    if cert_path.exists() and not args.force:
        print(f"[tls] esiste gia': {cert_path}")
        print(f"[tls] impronta SHA-256: {fingerprint(cert_path)}")
        print("[tls] per sostituirlo: --force (i client dovranno rifidarsi della nuova impronta)")
        return 0

    host_name = detect_name()
    lan_ip = detect_lan_ip()
    names = ["localhost", host_name]
    ips = ["127.0.0.1"]
    if lan_ip:
        ips.append(lan_ip)
    for name in args.extra_names:
        if name not in names:
            names.append(name)
    for ip in args.ips:
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            raise SystemExit(f"IP non valido: {ip}")
        if ip not in ips:
            ips.append(ip)

    if cert_path.exists() and not args.no_backup:
        stamp = socket.gethostname()
        backup = cert_path.with_suffix(f".crt.bak-{int(__import__('time').time())}")
        backup.write_bytes(cert_path.read_bytes())
        key_backup = key_path.with_suffix(f".key.bak-{int(__import__('time').time())}")
        key_backup.write_bytes(key_path.read_bytes())
        key_backup.chmod(0o600)  # una copia della chiave privata resta privata 0600
        print(f"[tls] copia del certificato precedente conservata: {backup} ({stamp})")

    tls_dir.mkdir(parents=True, exist_ok=True)
    key_path.unlink(missing_ok=True)
    cert_path.unlink(missing_ok=True)

    san = ", ".join([f"DNS:{n}" for n in names] + [f"IP:{i}" for i in ips])
    subject = f"/C=IT/O=KOVARA/OU=LAN-private/CN={host_name}"

    run([
        "openssl", "req", "-x509", "-newkey", "ec",
        "-pkeyopt", "ec_paramgen_curve:prime256v1",
        "-pkeyopt", "ec_param_enc:named_curve",
        "-nodes", "-keyout", str(key_path), "-out", str(cert_path),
        "-days", str(args.days), "-subj", subject,
        "-addext", f"subjectAltName={san}",
        "-addext", "basicConstraints=critical,CA:FALSE",
        "-addext", "keyUsage=critical,digitalSignature,keyEncipherment",
        "-addext", "extendedKeyUsage=serverAuth",
    ])
    key_path.chmod(0o600)  # la chiave privata non deve essere leggibile da altri utenti
    cert_path.chmod(0o644)

    verify = run(["openssl", "x509", "-in", str(cert_path), "-noout", "-text"])
    # OpenSSL 3 scrive gli IP come "IP Address:127.0.0.1", non come "IP:": accettare entrambe
    lines = [line.strip() for line in verify.splitlines()]
    san_index = next((i for i, line in enumerate(lines) if "Subject Alternative Name" in line), None)
    san_line = lines[san_index + 1] if san_index is not None and san_index + 1 < len(lines) else ""
    if "DNS:" not in san_line or ("IP Address:" not in san_line and "IP:" not in san_line):
        raise SystemExit(
            f"[tls] il certificato generato non ha un subjectAltName completo: {san_line or 'nessuno'} "
            "(HTTPS fallirebbe: il client non puo' verificare il nome richiesto)"
        )

    print(f"[tls] chiave : {key_path} (permessi {oct(key_path.stat().st_mode & 0o777)})")
    print(f"[tls] cert   : {cert_path}")
    print(f"[tls] soggetti: {', '.join(names)}")
    print(f"[tls] IP      : {', '.join(ips)}")
    print(f"[tls] subjectAltName dichiarato: {san_line}")
    print(f"[tls] validita': {args.days} giorni")
    print(f"[tls] impronta SHA-256: {fingerprint(cert_path)}")
    print(f"[tls] firma: EC P-256 self-signed (nessuna CA esterna: trust on first use)")
    print()
    print("Verifica manuale:")
    print(f"  openssl x509 -in {cert_path} -noout -subject -dates -ext subjectAltName")
    print("Client da configurare con questo certificato come CA:")
    print(f"  curl --cacert {cert_path} https://{lan_ip or '127.0.0.1'}:{settings.port}/health")
    print(f"  NODE_EXTRA_CA_CERTS={cert_path}  (estensione Pi)")
    print("Poi avviare il Core con TLS:")
    print("  .venv/bin/python scripts/core_launcher.py --check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
