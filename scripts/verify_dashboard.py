#!/usr/bin/env python3
"""Verifica reale della dashboard (FASE 5) contro il Core in esecuzione.

Prova ciò che i test con esperto finto non possono provare:
- pagina e asset serviti dal Core reale;
- WebSocket reale: autenticazione rifiutata senza chiave, snapshot, push delle
  risorse, ping/pong, eventi di un TASK REALE servito dalla Jetson;
- metriche calcolate da dati realmente persistiti (durata, token/s);
- RAM del processo Core misurata prima/dopo (la dashboard non e' un secondo processo).

Nessun segreto stampato: la API key viene letta dall'ambiente KOVARA_API_KEY
(usa `scripts/pi_session_key.py run --`).

Uso:
    .venv/bin/python scripts/pi_session_key.py run -- \
        .venv/bin/python scripts/verify_dashboard.py [--max-tokens 300]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx
import psutil
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import Settings  # noqa: E402

# Il trasporto non e' piu' una costante: il Core puo' servire http o https a seconda
# dell'unita' systemd. `client_targets()` parte dagli Settings reali (host, porta, certificato
# locale come CA) e mette per primo il trasporto cifrato se il certificato esiste.
SETTINGS = Settings.load()
TARGETS = SETTINGS.client_targets()
BASE_URL = (os.environ.get("KOVARA_BASE_URL") or TARGETS[0][0]).rstrip("/")
VERIFY: str | bool = os.environ.get("KOVARA_TLS_CA") or TARGETS[0][1]
CA_FILE = VERIFY if isinstance(VERIFY, str) else None
WS_URL = BASE_URL.replace("http://", "ws://").replace("https://", "wss://") + "/ws/live"
TLS_ATTESO = BASE_URL.startswith("https")

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}{': ' + detail if detail else ''}")
    return ok


def core_process() -> psutil.Process | None:
    """Trova il processo Core dal suo cmdline (solo lettura, nessun kill)."""
    for proc in psutil.process_iter(["pid", "cmdline"]):
        cmdline = proc.info.get("cmdline") or []
        if any("core.api:app" in part for part in cmdline) and proc.pid != os.getpid():
            return proc
    return None


def rss_mb(proc: psutil.Process | None) -> float:
    if proc is None:
        return -1.0
    try:
        return round(proc.memory_info().rss / 1e6, 1)
    except psutil.Error:
        return -1.0


def cert_san() -> tuple[list[str], list[str]]:
    """Nomi e IP dichiarati nel subjectAltName del certificato, letti con openssl."""
    if not CA_FILE:
        return [], []
    import re
    import subprocess

    out = subprocess.run(
        ["openssl", "x509", "-in", CA_FILE, "-noout", "-ext", "subjectAltName"],
        capture_output=True, text=True, timeout=30,
    ).stdout
    return re.findall(r"DNS:([^,\s]+)", out), re.findall(r"IP Address:([^,\s]+)", out)


def ws_ssl():
    """Contesto TLS per il WebSocket: fiducia solo nel certificato KOVARA (nessuna verify=False)."""
    if not CA_FILE:
        return None
    import ssl

    return ssl.create_default_context(cafile=CA_FILE)


async def read_frame(ws, timeout: float = 20.0) -> dict:
    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
    return json.loads(raw)


async def read_until(ws, wanted: str, limit: int = 40, timeout: float = 25.0) -> tuple[dict | None, list[str]]:
    seen: list[str] = []
    for _ in range(limit):
        try:
            frame = await read_frame(ws, timeout=timeout)
        except asyncio.TimeoutError:
            return None, seen
        seen.append(str(frame.get("type")))
        if frame.get("type") == wanted:
            return frame, seen
    return None, seen


async def main(max_tokens: int, skip_llm: bool) -> int:
    api_key = os.environ.get("KOVARA_API_KEY") or ""
    if not api_key:
        print("KOVARA_API_KEY non presente: usa scripts/pi_session_key.py run --", file=sys.stderr)
        return 2

    proc = core_process()
    rss_before = rss_mb(proc)
    print(f"[INFO] processo Core trovato: pid={getattr(proc, 'pid', 'nessuno')} RSS={rss_before} MB")
    print(f"[INFO] RAM disponibile host: {round(psutil.virtual_memory().available / 1e6, 1)} MB")

    async with httpx.AsyncClient(base_url=BASE_URL, verify=VERIFY, timeout=25.0) as http:
        # 1) pagina e asset
        health = (await http.get("/health")).json()
        check("core attivo (/health pubblico)", health.get("status") == "ok", f"uptime {health.get('uptime_s')}s")

        page = await http.get("/")
        ok = page.status_code == 200 and "Command Center" in page.text and "/static/chart.umd.min.js" in page.text
        check("pagina dashboard servita", ok, f"{page.status_code}, {len(page.content)} byte")
        check("pagina senza credenziali incorporate", api_key not in page.text, "nessun valore di chiave nel HTML")

        asset = await http.get("/static/chart.umd.min.js")
        check("Chart.js servito localmente (nessuna CDN)",
              asset.status_code == 200 and len(asset.content) > 100_000,
              f"{len(asset.content)} byte da /static/")

        anon = await http.get("/metrics/summary")
        check("rotte metriche protette (anonimo rifiutato)", anon.status_code == 401, f"HTTP {anon.status_code}")

        headers = {"X-API-Key": api_key}
        series = (await http.get("/metrics/series", headers=headers, params={"window_s": 900})).json()
        check("serie risorse persistite", series["samples_stored"] >= 1 and len(series["points"]) >= 1,
              f"{series['samples_stored']} campioni, {len(series['points'])} punti, fonte={series['source']}, "
              f"intervallo {series['interval_s']}s")
        check("dati non misurati dichiarati (non inventati)", bool(series["not_measured"]),
              " | ".join(series["not_measured"]))

        summary = (await http.get("/metrics/summary", headers=headers)).json()
        check("campionatore attivo nel Core reale", summary["collector"]["enabled"] and summary["collector"]["ticks"] >= 1,
              f"tick {summary['collector']['ticks']}, scritti {summary['collector']['samples_written']}")
        res = summary["resources"]["snapshot"]
        check("risorse reali nel summary", res["ram_total_mb"] > 0 and summary["resources"]["samples_stored"] >= 1,
              f"RAM {res['ram_available_mb']} MB liberi di {res['ram_total_mb']} MB, "
              f"CPU {res['cpu_percent']}%, temp {res['temperature_c']}")

        settings = (await http.get("/settings", headers=headers)).json()
        core_block = settings["core"]
        check("limiti di sicurezza dichiarati da /settings",
              core_block["http_max_concurrency"] > 0 and core_block["image_max_mb"] > 0,
              f"concorrenza HTTP max {core_block['http_max_concurrency']}, imagini max "
              f"{core_block['image_max_mb']} MB, max_attempts {core_block['max_attempts']}")
        check("trasporto dichiarato dal Core coerente con la verifica reale",
              core_block["transport_encryption"] == TLS_ATTESO,
              f"/settings dice https={core_block['transport_encryption']}, la verifica gira su "
              f"{BASE_URL.split('://')[0]}://{SETTINGS.client_host}:{SETTINGS.port}")
        check("soglie risorse esposte", settings["thresholds"]["min_free_ram_mb"] > 0,
              f"min_free_ram_mb={settings['thresholds']['min_free_ram_mb']}")

        bench = (await http.get("/metrics/benchmarks", headers=headers)).json()
        runs = bench.get("runs", [])
        check("benchmark letti dai file reali", len(runs) >= 1,
              f"{len(runs)} run da {bench.get('directory')}")
        if runs:
            model = (runs[0].get("models_results") or [{}])[0]
            check("TTFT e tok/s dei benchmark esposti", "ttft_avg_s" in model and "gen_tok_s" in model,
                  f"{model.get('model_id')}: TTFT {model.get('ttft_avg_s')}s, {model.get('gen_tok_s')} tok/s")

        backups = (await http.get("/metrics/backups", headers=headers)).json()
        check("inventario backup leggibile", "directory" in backups,
              f"{backups.get('directory')} — {len(backups.get('files', []))} file. {backups.get('note', '')}")

        # 2) trasporto cifrato e sessioni (criterio 12: HTTPS/WSS + JWT)
        check("sessioni JWT dichiarate attive", core_block["jwt"] is True,
              f"ttl {core_block['jwt_ttl_s']}s, secret presente={core_block['jwt_secret_present']}, "
              f"revoche in memoria={core_block['jwt_revoked_sessions']}")

        if TLS_ATTESO:
            # a) http in chiaro sulla porta TLS: deve essere rifiutato, non servito
            try:
                async with httpx.AsyncClient(
                    base_url=f"http://{SETTINGS.client_host}:{SETTINGS.port}", timeout=8.0
                ) as chiaro:
                    risposta = await chiaro.get("/health")
                    ok_chiaro = risposta.status_code >= 400
                    esito = f"HTTP {risposta.status_code}: {(risposta.text or '')[:60]}"
            except Exception as exc:  # noqa: BLE001
                ok_chiaro, esito = True, f"{type(exc).__name__}"
            check("http in chiaro rifiutato sulla porta TLS", ok_chiaro, esito)

            # b) senza il nostro certificato la connessione deve fallire (niente trust cieco).
            # Il contesto qui e' costruito esplicitamente sul CA bundle di certifi: se si usasse
            # il default si verrebbe ingannati da SSL_CERT_FILE esportato da qualche wrapper
            # (osservato il 2026-11-25: `pi_session_key.py run` esportava il nostro CA e la
            # verifica passava senza CA reale).
            import certifi
            import ssl as _ssl

            strict_context = _ssl.create_default_context(cafile=certifi.where())
            try:
                async with httpx.AsyncClient(
                    base_url=f"https://{SETTINGS.client_host}:{SETTINGS.port}",
                    verify=strict_context, timeout=8.0
                ) as strict:
                    await strict.get("/health")
                ok_noca, esito = False, "accettato senza CA: troppo losco"
            except Exception as exc:  # noqa: BLE001
                text = str(exc).lower()
                ok_noca = ("certificate" in text or "ssl" in text or "cert" in text)
                esito = f"{type(exc).__name__}: {str(exc)[:70]}"
            check("https senza CA rifiutato", ok_noca,
                  f"{esito} | SSL_CERT_FILE nell'ambiente: {os.environ.get('SSL_CERT_FILE', 'assente')}")

            # c) un nome non dichiarato nel subjectAltName deve essere rifiutato. Qui si usa un
            # IP locale reale (127.0.0.2 e' raggiungibile senza DNS) ma assente nel certificato:
            # cosi' il fallimento deve essere 'hostname mismatch', non 'nome non risolto'.
            declared_dns, declared_ips = cert_san()
            wild_ip = next((ip for ip in ("127.0.0.2", "127.0.0.3") if ip not in declared_ips), "127.0.0.2")
            try:
                async with httpx.AsyncClient(
                    base_url=f"https://{wild_ip}:{SETTINGS.port}", verify=CA_FILE, timeout=8.0
                ) as wild:
                    await wild.get("/health")
                ok_san, esito = False, f"accettato {wild_ip}, che il certificato non dichiara"
            except Exception as exc:  # noqa: BLE001
                text = str(exc).lower()
                ok_san = ("hostname mismatch" in text or "certificate" in text) and "name or service" not in text
                esito = f"{type(exc).__name__}: {str(exc)[:80]}"
            check("indirizzo non dichiarato nel certificato rifiutato", ok_san,
                  f"prova su {wild_ip} (SAN: IP={declared_ips} DNS={declared_dns}) → {esito}")

            # d) un indirizzo dichiarato nel certificato deve invece funzionare
            extra_ip = next((ip for ip in declared_ips if ip != "127.0.0.1"), None)
            if extra_ip:
                try:
                    async with httpx.AsyncClient(
                        base_url=f"https://{extra_ip}:{SETTINGS.port}", verify=CA_FILE, timeout=8.0
                    ) as lan:
                        health_lan = await lan.get("/health")
                    check("indirizzo LAN dichiarato nel certificato servito",
                          health_lan.status_code == 200,
                          f"https://{extra_ip}:{SETTINGS.port} → HTTP {health_lan.status_code}")
                except Exception as exc:  # noqa: BLE001
                    check("indirizzo LAN dichiarato nel certificato servito", False,
                          f"{type(exc).__name__}: {exc}")

            check("dashboard servita via https", BASE_URL.startswith("https"), f"CA usato: {CA_FILE}")

        login = await http.post("/auth/login", json={"api_key": api_key})
        body = login.json() if login.status_code == 200 else {}
        token = body.get("token") or ""
        check("POST /auth/login emette una sessione", bool(token),
              f"HTTP {login.status_code}, token {(token[:10] + '…') if token else 'nessuno'} "
              f"({len(token)} char), tipo {body.get('token_type')}")
        check("la risposta di login non contiene materiale di firma",
              "secret" not in json.dumps(body).lower(), "nessun campo 'secret' nella risposta")
        if token:
            bearer = {"Authorization": f"Bearer {token}"}
            via_session = await http.get("/metrics/summary", headers=bearer)
            check("rotta protetta servita con Bearer", via_session.status_code == 200,
                  f"HTTP {via_session.status_code}")
            info = (await http.get("/auth/session", headers=bearer)).json()
            check("/auth/session dichiara la sessione",
                  info.get("mode") == "jwt" and bool(info.get("session", {}).get("principal")),
                  json.dumps(info.get("session", {}), ensure_ascii=False))

            head, payload, signature = token.split(".")
            flipped = payload[:-1] + ("A" if payload[-1] != "A" else "B")
            tampered = await http.get("/metrics/summary",
                                      headers={"Authorization": f"Bearer {head}.{flipped}.{signature}"})
            check("token manomesso rifiutato", tampered.status_code == 401, f"HTTP {tampered.status_code}")
            forged = await http.get("/metrics/summary", headers={
                "Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJxdWFsY21vIn0." + "z" * 43})
            check("token forgeggiato rifiutato", forged.status_code == 401, f"HTTP {forged.status_code}")
            with_key = await http.get("/metrics/summary", headers=headers)
            check("le API key restano valide per i client macchina", with_key.status_code == 200,
                  f"HTTP {with_key.status_code} con X-API-Key")

            try:
                async with websockets.connect(WS_URL, open_timeout=12, ssl=ws_ssl()) as ws:
                    await ws.send(json.dumps({"action": "auth", "token": token}))
                    welcome = await read_frame(ws, timeout=15)
                    ok = welcome.get("type") == "welcome" and str(welcome.get("principal", "")).startswith("session:")
                    check("WebSocket autenticato con sessione JWT", ok,
                          json.dumps({"principal": welcome.get("principal"),
                                      "client_id": welcome.get("client_id")}, ensure_ascii=False))
            except Exception as exc:  # noqa: BLE001
                check("WebSocket autenticato con sessione JWT", False, f"{type(exc).__name__}: {exc}")

            try:
                async with websockets.connect(WS_URL, open_timeout=12, ssl=ws_ssl()) as ws:
                    await ws.send(json.dumps({"action": "auth", "token": "non.un.token"}))
                    frame = await read_frame(ws, timeout=15)
                    check("WebSocket rifiuta un token invalido", frame.get("type") == "auth_error",
                          json.dumps(frame.get("detail", ""), ensure_ascii=False))
            except Exception as exc:  # noqa: BLE001
                check("WebSocket rifiuta un token invalido", False, f"{type(exc).__name__}: {exc}")

            logout = await http.post("/auth/logout", headers=bearer)
            after = await http.get("/metrics/summary", headers=bearer)
            check("logout revoca la sessione",
                  logout.status_code == 200 and logout.json().get("revoked") is True
                  and after.status_code == 401,
                  f"logout HTTP {logout.status_code}, poi lo stesso Bearer HTTP {after.status_code}")
            ancora = await http.get("/metrics/summary", headers=headers)
            check("revocare una sessione non tocca le API key", ancora.status_code == 200,
                  f"HTTP {ancora.status_code}")

        # fughe di credenziali nei log: token e API key non devono comparire
        log_text = ""
        for log_file in (SETTINGS.log_path, SETTINGS.base_dir / "data" / "logs" / "uvicorn.out"):
            if log_file.exists():
                log_text += log_file.read_text(encoding="utf-8", errors="replace")[-200_000:]
        check("token di sessione assenti nei log",
              (not token) or token not in log_text,
              f"{len(log_text)} char di log analizzati, nessun token trovato")
        check("API key assente nei log", api_key not in log_text,
              "la chiave usata per il login non compare nei file di log")

        # 3) WebSocket: autenticazione rifiutata
        try:
            async with websockets.connect(WS_URL, open_timeout=10, ssl=ws_ssl()) as ws:
                await ws.send(json.dumps({"action": "auth", "api_key": "chiave-non-valida"}))
                frame = await read_frame(ws, timeout=15)
                check("WebSocket rifiuta chiave invalida", frame.get("type") == "auth_error",
                      json.dumps(frame.get("detail", "")))
        except Exception as exc:  # noqa: BLE001
            check("WebSocket rifiuta chiave invalida", False, f"{type(exc).__name__}: {exc}")

        # 3) WebSocket autenticato: snapshot, push risorse, ping/pong
        async with websockets.connect(WS_URL, open_timeout=10, ssl=ws_ssl()) as ws:
            await ws.send(json.dumps({"action": "auth", "api_key": api_key}))
            welcome = await read_frame(ws, timeout=15)
            check("WebSocket autenticato (welcome)", welcome.get("type") == "welcome",
                  f"principal={welcome.get('principal')} heartbeat={welcome.get('heartbeat_s')}s")

            snapshot, seen = await read_until(ws, "snapshot")
            ok = bool(snapshot) and "experts" in snapshot["data"]["status"]
            check("snapshot iniziale via WebSocket", ok,
                  f"{len(snapshot['data']['status']['experts'])} esperti, coda {snapshot['data']['status']['queue']['counts']}"
                  if ok else f"visti solo: {seen}")

            pushed, seen = await read_until(ws, "resources", limit=30, timeout=30)
            check("Core spinge le risorse senza richiesta", bool(pushed),
                  f"RAM {pushed['data']['ram_available_mb']} MB" if pushed else f"visti solo: {seen}")

            await ws.send(json.dumps({"action": "ping", "ts": 42.0}))
            pong, seen = await read_until(ws, "pong")
            check("ping/pong sul canale live", bool(pong) and pong.get("client_ts") == 42.0,
                  "" if pong else f"visti solo: {seen}")

            # 4) evento di un task reale: il bus porta l'evento al client
            if skip_llm:
                print("[SKIP] task reale saltato (--no-llm)")
            else:
                created = (await http.post("/tasks", headers=headers, json={
                    "kind": "general",
                    "prompt": "Rispondi con una sola parola: rosso o blu?",
                    "max_tokens": max_tokens,
                    "priority": 9,
                    "dedupe_key": f"dash-verify-{int(time.time())}",
                })).json()
                task_id = created["task"]["id"]
                print(f"[INFO] task reale creato {task_id[:8]} (esperto servito dalla Jetson)")
                events: list[str] = []
                completed = None
                for _ in range(90):
                    frame, _seen = await read_until(ws, "event", limit=1)
                    if not frame:
                        break
                    events.append(frame["data"]["event_type"])
                    if frame["data"]["event_type"] in ("task_completed", "task_completed_degraded", "task_failed"):
                        completed = frame
                        break
                check("eventi del task reale arrivati al WebSocket",
                      bool(completed) and "task_started" in events,
                      f"sequenza: {' -> '.join(events)}")
                if completed:
                    task = (await http.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
                    check("task reale completato con dati reali",
                          task["status"] == "completed",
                          f"modello={(task['model_served'] or '-').split('/')[-1]}, "
                          f"{task['completion_tokens']} token in {task['elapsed_ms']} ms, "
                          f"degraded={task.get('notes') or '-'}")
                    metrics = (await http.get("/metrics/tasks", headers=headers, params={"limit": 30})).json()
                    entry = next((p for p in metrics["points"] if p["id"] == task_id), None)
                    check("durata e token/s del task reale nelle metriche",
                          bool(entry) and entry["elapsed_ms"] > 0 and (entry["tokens_per_s"] or 0) > 0,
                          json.dumps(entry, ensure_ascii=False)[:220] if entry else "assente")

            hub = (await http.get("/settings", headers=headers)).json()["dashboard"]["hub"]
            check("hub live sotto controllo (client e frame)", hub["clients"] >= 1,
                  f"client {hub['clients']}, frame inviati {hub['frames_sent']}, scartati {hub['dropped_frames']}")

    proc_after = core_process()
    rss_after = rss_mb(proc_after)
    same = proc is not None and proc_after is not None and proc.pid == proc_after.pid
    check("RAM del processo Core misurata prima/dopo", same and rss_after > 0,
          f"{rss_before} MB -> {rss_after} MB (nessun secondo processo residente)")

    critical = [name for name, ok, _ in results if not ok]
    print(f"\n===== {len(results) - len(critical)}/{len(results)} verifiche superate =====")
    if critical:
        print("CRITICHE:", "; ".join(critical))
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verifica dashboard KOVARA (FASE 5)")
    parser.add_argument("--max-tokens", type=int, default=300)
    parser.add_argument("--no-llm", action="store_true", help="salta il task reale sulla Jetson")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.max_tokens, args.no_llm)))
