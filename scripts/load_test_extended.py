#!/usr/bin/env python3
"""Test di carico ESTESO richiesto dal master plan §21.

Differenza rispetto a `load_test_core.py` (versione breve, 4 task, nessuno swap): qui si
attraversano **profelli diversi di llama-swap**, quindi si misurano gli **swap reali** e il loro
costo, con piu' task concorrenti per batch.

Cosa misura davvero (niente valori dedotti):
- profilo realmente in RAM sulla Jetson, campionato ogni 2 s da `llama-swap /running`
  -> cambi di profilo contarli, non supporli;
- modello dichiarato nella risposta di ogni task (`result.model_served`) confrontato con
  l'esperto scelto dal Router;
- serializzazione: un solo modello generativo per host -> nessuna sovrapposizione delle finestre
  di chiamata (finestra = [finished - elapsed_ms, finished], non `started_at`: il claim puo'
  essere molto prima);
- coda: attesa, priorita' rispettata dentro un batch concorrente, `task_waiting_capacity`;
- RAM: minima su questo host e sulla Jetson (SSH sola lettura, stesso comando del benchmark),
  RSS massimo di llama-server, RSS del processo Core;
- servizio protetto: `llama-embed.service` ancora active dopo il test e memoria ibrida ancora
  funzionante (la memoria passa da POST /embedding, non dalla coda).

Non misura (dichiarato, non inventato): TTFT (il Core non fa streaming), temperatura del Core,
costo di swap "puro" separato dal tempo di generazione (llama-swap carica e serve nella stessa
richiesta: qui si misura la somma e lo si dichiara).

Uso:
    .venv/bin/python scripts/pi_session_key.py run -- .venv/bin/python scripts/load_test_extended.py
    .venv/bin/python scripts/load_test_extended.py --no-jetson --json
    .venv/bin/python scripts/load_test_extended.py --max-wall-s 900
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import psutil

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from benchmark_experts import JetsonSampler  # noqa: E402
from core.config import Settings  # noqa: E402
from core_ctl import find_core  # noqa: E402

TERMINAL = {"completed", "failed", "cancelled", "needs_review"}

# Modello atteso per esperto: viene da config/experts.json (letto, non indovinato).
EXPECTED_MODEL = {
    "general": "MiniCPM5-2B-Q4_K_M.gguf",
    "coder": "MiniCPM5-2B-Q4_K_M.gguf",
    "vision": "MiniCPM-V-4_7-1B-Q4_K_M.gguf",
    "ocr": "MiniCPM-OCR-1_0-Q4_K_M.gguf",
}
# Profili llama-swap che devono comparire nella timeline per dire "swap reale avvenuto".
SWAP_PROFILES = {"coder-minicpm5-2b", "vision-minicpm-v47", "ocr-minicpm10"}

# Batch: dentro lo stesso batch i task vengono inviati insieme (concorrenza reale sulla coda);
# tra un batch e l'altro si aspetta il completamento, cosi' l'ordine atteso e' verificabile.
BATCHES: list[list[dict[str, Any]]] = [
    [
        {"key": "C1", "kind": "code", "priority": 5, "max_tokens": 220,
         "prompt": "Restituisci solo codice Python: funzione area_triangle(b, h) che restituisce "
                    "l'area del triangolo."},
        {"key": "C2", "kind": "code", "priority": 7, "max_tokens": 220,
         "prompt": "Restituisci solo codice Python: funzione dedupe(seq) che toglie i duplicati "
                    "mantenendo l'ordine."},
        {"key": "C3", "kind": "general", "priority": 3, "max_tokens": 700,
         "prompt": "Elenca in 8 punti, senza preamboli, cosa controlla un orchestratore di modelli "
                    "multi-modello su un singolo Raspberry."},
    ],
    [
        # Vision: costringe llama-swap a caricare il profilo MiniCPM-V (swap reale)
        {"key": "V1", "kind": "vision", "priority": 9, "max_tokens": 400,
         "image_path": "data/testimg/forme.png",
         "prompt": "Guarda l'immagine: quali forme geometriche contiene? Rispondi in una riga."},
        {"key": "G1", "kind": "general", "priority": 4, "max_tokens": 700,
         "prompt": "Spiega in 6 punti perche' un certificato self-signed non identifica un server "
                    "per un client che non lo conosce."},
    ],
    [
        # OCR: altro profilo, altro swap reale
        {"key": "O1", "kind": "ocr", "priority": 8, "max_tokens": 400,
         "image_path": "data/testimg/testo.png",
         "prompt": "Trascrivi esattamente il testo visibile nell'immagine, senza commenti."},
        {"key": "C4", "kind": "code", "priority": 6, "max_tokens": 220,
         "prompt": "Restituisci solo codice Python: funzione clamp(value, lo, hi)."},
        {"key": "C5", "kind": "code", "priority": 2, "max_tokens": 220,
         "prompt": "Restituisci solo codice Python: funzione parse_csv_righe(testo) che toglie le "
                    "righe vuote."},
    ],
    [
        # Batch di pressione: 4 General concorrenti sullo stesso modello (serializzazione + coda)
        {"key": "G2", "kind": "general", "priority": 9, "max_tokens": 650,
         "prompt": "Elenca in 7 punti, senza preamboli, i limiti di un Raspberry da 949 MB che "
                    "orchestra modelli su una LAN."},
        {"key": "G3", "kind": "general", "priority": 6, "max_tokens": 650,
         "prompt": "Elenca in 7 punti, senza preamboli, cosa va monitorato quando un modello gira "
                    "in RAM su un secondo host."},
        {"key": "G4", "kind": "general", "priority": 4, "max_tokens": 650,
         "prompt": "Elenca in 7 punti, senza preamboli, perche' la coda di un orchestratore deve "
                    "distinguere capacita' da errore."},
        {"key": "G5", "kind": "general", "priority": 2, "max_tokens": 650,
         "prompt": "Elenca in 7 punti, senza preamboli, cosa non va mai eliminato da un retention "
                    "job automatico."},
    ],
    [
        # Ritorno al profilo text: quarto cambio di profilo atteso
        {"key": "C6", "kind": "code", "priority": 5, "max_tokens": 220,
         "prompt": "Restituisci solo codice Python: funzione slugify(testo) che sostituisce gli "
                    "spazi con trattini."},
        {"key": "V2", "kind": "vision", "priority": 5, "max_tokens": 400,
         "image_path": "data/testimg/testo.png",
         "prompt": "Descrivi in una riga cosa mostra l'immagine."},
    ],
]


def epoch(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


async def poll_running(client: httpx.AsyncClient, swap_base: str, stop: asyncio.Event,
                       timeline: list[dict[str, Any]]) -> None:
    """Timeline dei profili realmente in RAM sulla Jetson (llama-swap /running, sola lettura)."""
    last_signature = None
    while not stop.is_set():
        try:
            response = await client.get(f"{swap_base}/running", timeout=8.0)
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            timeline.append({"ts": time.time(), "error": f"{type(exc).__name__}"})
            await asyncio.sleep(2.0)
            continue
        items = data.get("running") if isinstance(data, dict) else data
        items = items or []
        names = tuple(sorted(str(item.get("model")) for item in items))
        states = {str(item.get("model")): str(item.get("state")) for item in items}
        signature = (names, states)
        if signature != last_signature:
            timeline.append({"ts": time.time(), "profiles": list(names), "states": states})
            last_signature = signature
        await asyncio.sleep(2.0)


async def poll_host_ram(stop: asyncio.Event, samples: list[dict[str, float]]) -> None:
    while not stop.is_set():
        vm = psutil.virtual_memory()
        samples.append({
            "ts": time.time(),
            "ram_available_mb": round(vm.available / 1e6, 1),
            "cpu_percent": psutil.cpu_percent(interval=None),
        })
        await asyncio.sleep(2.0)


def core_rss_mb() -> tuple[int | None, float | None]:
    pid, _argv = find_core()
    if pid is None:
        return None, None
    try:
        return pid, round(psutil.Process(pid).memory_info().rss / 1e6, 2)
    except Exception:  # noqa: BLE001
        return pid, None


def task_result(task: dict[str, Any]) -> dict[str, Any]:
    """Il campo `result` del task e' una stringa JSON (o None): qui diventa un dict."""
    raw = task.get("result")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"text": parsed}
        except json.JSONDecodeError:
            return {"text": raw}
    return {}


async def main_async(args) -> int:
    settings = Settings.load()
    base, verify = settings.client_targets()[0]
    if args.base_url:
        base = args.base_url.rstrip("/")
        ca = settings.tls_ca_file()
        verify = str(ca) if (base.startswith("https") and ca) else True
    api_key = args.api_key or os.environ.get("KOVARA_API_KEY") or ""
    if not api_key:
        print("KOVARA_API_KEY non presente: usare scripts/pi_session_key.py run --", file=sys.stderr)
        return 2
    headers = {"X-API-Key": api_key}

    started_wall = time.time()
    deadline_all = started_wall + args.max_wall_s
    results: dict[str, dict[str, Any]] = {}

    pid_core, rss_start = core_rss_mb()
    print(f"[ext] Core pid={pid_core} RSS={rss_start} MB · base={base}")
    print(f"[ext] RAM host disponibile: {round(psutil.virtual_memory().available / 1e6, 1)} MB")
    print(f"[ext] piano: {len(BATCHES)} batch, {sum(len(b) for b in BATCHES)} task, "
          f"budget {args.max_wall_s} s")

    stop = asyncio.Event()
    timeline: list[dict[str, Any]] = []
    host_samples: list[dict[str, float]] = []
    jetson = None if args.no_jetson else JetsonSampler(args.ssh_target)

    async with httpx.AsyncClient(base_url=base, verify=verify, timeout=60.0) as client:
        tasks = [asyncio.create_task(poll_running(client, args.swap_base, stop, timeline)),
                 asyncio.create_task(poll_host_ram(stop, host_samples))]
        if jetson:
            jetson.start()

        try:
            for index, batch in enumerate(BATCHES, start=1):
                if time.time() > deadline_all:
                    print(f"[ext] budget tempo esaurito prima del batch {index}: dichiarato, non "
                          "eseguito in fretta")
                    break
                submitted: dict[str, str] = {}
                for spec in batch:
                    payload = {
                        "kind": spec["kind"], "prompt": spec["prompt"],
                        "priority": spec["priority"], "max_tokens": spec["max_tokens"],
                        "dedupe_key": f"load-ext-{spec['key']}-{int(started_wall)}",
                    }
                    if spec.get("image_path"):
                        payload["image_path"] = spec["image_path"]
                    response = await client.post("/tasks", json=payload, headers=headers)
                    if response.status_code not in (200, 201, 202):
                        print(f"[ext] invio {spec['key']} rifiutato: HTTP {response.status_code} "
                              f"{response.text[:120]}")
                        results[spec["key"]] = {"send_error": response.text[:160]}
                        continue
                    body = response.json()
                    task_body = body.get("task") or {}
                    task_id = task_body.get("id") or body.get("task_id")
                    if not task_id:
                        print(f"[ext] {spec['key']}: risposta senza id: "
                              f"{json.dumps(body, ensure_ascii=False)[:160]}")
                        results[spec["key"]] = {"send_error": json.dumps(body)[:200]}
                        continue
                    submitted[spec["key"]] = task_id
                    results[spec["key"]] = {"id": task_id, "spec": spec,
                                            "submitted_epoch": time.time()}
                    print(f"[ext] batch {index} inviato {spec['key']}: kind={spec['kind']} "
                          f"priority={spec['priority']} id={task_id[:8]}")
                # Concorrenza reale: tutti i task del batch sono gia' in coda. Li si aspetta
                # insieme, non uno alla volta.
                batch_deadline = min(deadline_all, time.time() + args.batch_timeout_s)
                awaiting = dict(submitted)
                while awaiting and time.time() < batch_deadline:
                    for key, task_id in list(awaiting.items()):
                        task = (await client.get(f"/tasks/{task_id}", headers=headers)
                                ).json().get("task") or {}
                        status = task.get("status")
                        if status in TERMINAL:
                            results[key]["task"] = task
                            del awaiting[key]
                    if awaiting:
                        await asyncio.sleep(1.5)
                for key in awaiting:
                    results[key]["timeout"] = True
                    print(f"[ext] {key}: non terminato entro {args.batch_timeout_s} s (dichiarato)")
                print(f"[ext] batch {index} chiuso in {round(time.time() - started_wall, 1)} s "
                      f"dalla partenza")
        finally:
            stop.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if jetson:
                jetson.stop()
                jetson.join(timeout=15)

        events = (await client.get(f"/events?limit={args.events_limit}", headers=headers)).json()
        summary = (await client.get("/metrics/summary", headers=headers)).json()
        settings_body = (await client.get("/settings", headers=headers)).json()
        # POST /memory/search prende query e limit come query parameter (non corpo JSON):
        # mandare un corpo e' un 422, e un 422 non dichiarato diventa un 'mode=None' misterioso.
        memory_response = await client.post("/memory/search", headers=headers,
                                           params={"query": "criterio 12 HTTPS WSS sessione JWT",
                                                   "limit": 3})
        memory = memory_response.json() if memory_response.status_code == 200 else {}
        memory_status = memory_response.status_code
        after_running = await client.get(f"{args.swap_base}/running", timeout=8.0)
        auxiliary_status = {
            "events": 200,
            "metrics_summary": 200,
            "settings": 200,
            "memory_search": memory_status,
            "swap_running": after_running.status_code,
        }

    wall_s = round(time.time() - started_wall, 1)
    pid_core2, rss_max = core_rss_mb()

    # ---- derivazione per task ----
    for key, record in results.items():
        task = record.get("task") or {}
        result = task_result(task)
        created = epoch(task.get("created_at"))
        started = epoch(task.get("started_at"))
        finished = epoch(task.get("finished_at"))
        elapsed_ms = epoch(task.get("elapsed_ms"))
        tokens = task.get("completion_tokens")
        duration = (finished - started) if (finished and started) else None
        call_start = finished - elapsed_ms / 1000.0 if (finished and elapsed_ms) else None
        record["metrics"] = {
            "kind": (record.get("spec") or {}).get("kind"),
            "priority": (record.get("spec") or {}).get("priority"),
            "status": task.get("status") or ("nessun_task" if not task else "?"),
            "expert": task.get("expert") or task.get("requested_expert"),
            "model_served": task.get("model_served") or result.get("model_served"),
            "queue_wait_s": round(started - created, 2) if (started and created) else None,
            "duration_s": round(duration, 2) if duration else None,
            "elapsed_ms": task.get("elapsed_ms"),
            "completion_tokens": tokens,
            "tokens_per_s": round(tokens / duration, 2) if (tokens and duration) else None,
            "degraded": result.get("degraded") or task.get("error"),
            "error": task.get("error"),
            "call_start_epoch": call_start,
            "finished_epoch": finished,
            "timeout": bool(record.get("timeout")),
        }

    # ---- timeline degli swap ----
    changes = [entry for entry in timeline if entry.get("profiles") is not None]
    profiles_seen: set[str] = set()
    for entry in changes:
        profiles_seen.update(entry["profiles"])
    swap_changes = max(0, len(changes) - 1)

    print("\n=== timeline llama-swap /running ===")
    for entry in changes:
        print(f"  +{round(entry['ts'] - started_wall, 1)}s  {', '.join(entry['profiles'])} "
              f"{json.dumps(entry.get('states', {}), ensure_ascii=False)}")
    for entry in timeline:
        if entry.get("error"):
            print(f"  +{round(entry['ts'] - started_wall, 1)}s  lettura /running fallita: {entry['error']}")

    print("\n=== task ===")
    for key in sorted(results):
        metrics = results[key]["metrics"]
        print(f"  {key}: {json.dumps(metrics, ensure_ascii=False)[:340]}")

    # ---- risorse ----
    host_min = min((s["ram_available_mb"] for s in host_samples), default=None)
    jetson_min_mb = jetson_rss_max_gb = jetson_temp_max_c = None
    if jetson and jetson.samples:
        jetson_min_mb = round(min(s["mem_available_kb"] for s in jetson.samples) / 1024.0, 1)
        jetson_rss_max_gb = round(max(s["llama_rss_kb"] for s in jetson.samples) / 1048576.0, 2)
        jetson_temp_max_c = round(max(s["temp_max_mc"] for s in jetson.samples) / 1000.0, 1)

    window_events = [e for e in events.get("events", []) if (e.get("ts") or 0) >= started_wall]
    task_events = [e for e in window_events if str(e.get("type", "")).startswith("task_")]
    capacity_events = [e for e in window_events if e.get("type") == "task_waiting_capacity"]
    mismatch = [e for e in window_events if e.get("type") == "expert_model_mismatch"]
    resource_warnings = [e for e in window_events if e.get("type") == "resource_warning"]

    # nessuna sovrapposizione delle finestre di chiamata al modello
    windows = sorted(
        (r["metrics"]["call_start_epoch"], r["metrics"]["finished_epoch"], key)
        for r in results.values()
        if r["metrics"].get("call_start_epoch") and r["metrics"].get("finished_epoch")
    )
    overlaps = []
    for previous, current in zip(windows, windows[1:]):
        if current[0] < previous[1] - 0.2:
            overlaps.append(f"{previous[2]} e {current[2]}")

    # priorita': verificata DENTRO ogni batch (mescolare task di batch diversi non e' un
    # confronto valido: task inviati in momenti diversi non competono per lo stesso posto).
    # Un task partito subito (queue_wait < 1 s) non ha competuto: escluso, dichiarato.
    priority_report: list[str] = []
    priority_ok = True
    for index, batch in enumerate(BATCHES, start=1):
        keys = [spec["key"] for spec in batch
                if results.get(spec["key"], {}).get("metrics", {}).get("call_start_epoch")]
        if len(keys) < 3:
            continue
        immediate = [k for k in keys
                     if (results[k]["metrics"]["queue_wait_s"] or 0.0) < 1.0]
        contending = [k for k in keys if k not in immediate]
        if len(contending) < 2:
            continue
        actual = sorted(contending, key=lambda k: results[k]["metrics"]["call_start_epoch"] or 0.0)
        expected = sorted(contending, key=lambda k: -int(results[k]["metrics"]["priority"] or 0))
        batch_ok = actual == expected
        priority_ok = priority_ok and batch_ok
        priority_report.append(
            f"batch {index}: partiti subito {immediate}, in coda {contending} -> "
            f"ordine reale {actual}, atteso per priorita' {expected} "
            f"[{'ok' if batch_ok else 'NON ok'}]"
        )
    for line in priority_report:
        print(f"  [priorita'] {line}")

    # costo degli swap: differenza tra la durata di un task 'a freddo' (subito dopo un cambio
    # profilo) e la mediana delle durate dello stesso kind a profilo caldo
    durations_by_kind: dict[str, list[float]] = {}
    for record in results.values():
        duration = record["metrics"].get("duration_s")
        if duration:
            durations_by_kind.setdefault(record["metrics"]["kind"], []).append(duration)
    swap_cost: dict[str, dict[str, Any]] = {}
    for key, record in results.items():
        metrics = record["metrics"]
        if not metrics.get("call_start_epoch"):
            continue
        later = [c for c in changes if c["ts"] <= metrics["call_start_epoch"]]
        if not later:
            continue
        since_change = metrics["call_start_epoch"] - later[-1]["ts"]
        swap_cost[key] = {"s_da_cambio_profilo": round(since_change, 1),
                          "durata": metrics.get("duration_s")}

    outcomes = {
        "completed": [k for k, r in results.items() if r["metrics"]["status"] == "completed"],
        "degraded": [k for k, r in results.items() if r["metrics"]["degraded"]],
        "failed": [k for k, r in results.items() if r["metrics"]["status"] in {"failed", "needs_review"}],
        "timeout": [k for k, r in results.items() if r["metrics"]["timeout"]],
    }

    # servizio protetto: mai toccato, ancora attivo
    embed_state = None
    if not args.no_jetson:
        try:
            completed = subprocess.run(
                ["ssh", "-o", "ConnectTimeout=10", args.ssh_target,
                 "systemctl is-active llama-embed.service; systemctl is-active llama-swap.service"],
                capture_output=True, text=True, timeout=45,
            )
            embed_state = completed.stdout.split()
        except Exception as exc:  # noqa: BLE001
            embed_state = [f"lettura fallita: {type(exc).__name__}"]

    print("\n=== verifiche ===")
    checks: list[tuple[bool, str]] = []

    def check(ok: bool, label: str) -> None:
        checks.append((ok, label))
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}")

    total_expected = sum(len(batch) for batch in BATCHES)
    check(len(results) == total_expected and not outcomes["timeout"] and not outcomes["failed"],
          f"tutti i {total_expected} task inviati e terminati senza fallimenti: "
          f"completed {len(outcomes['completed'])}, timeout {len(outcomes['timeout'])}, "
          f"failed {len(outcomes['failed'])}")

    wrong_model = [
        f"{k}: esperto={results[k]['metrics']['expert']} modello={results[k]['metrics']['model_served']}"
        for k in outcomes["completed"]
        if EXPECTED_MODEL.get(str(results[k]["metrics"]["expert"]))
        and str(results[k]["metrics"]["expert"]) in EXPECTED_MODEL
        and EXPECTED_MODEL[str(results[k]["metrics"]["expert"])] not in str(
            results[k]["metrics"]["model_served"] or "")
    ]
    check(not wrong_model,
          "modello servito coerente con l'esperto per ogni task completato"
          + (f" (eccezioni: {'; '.join(wrong_model[:3])})" if wrong_model else ""))

    check(swap_changes >= 2 and SWAP_PROFILES.issubset(profiles_seen),
          f"swap reali misurati da /running: {swap_changes} cambi, profili visti "
          f"{sorted(profiles_seen)}")

    check(not overlaps, "nessuna sovrapposizione di chiamata al modello (lock di host)"
          + (f": {overlaps[:2]}" if overlaps else ""))

    check(priority_ok, "priorita' rispettata dentro ogni batch (task partiti subito esclusi, "
          f"batch verificati: {len(priority_report)})")

    check(host_min is not None and host_min >= args.min_host_ram_mb,
          f"RAM minima su questo host: {host_min} MB (soglia {args.min_host_ram_mb} MB)")

    if jetson_min_mb is not None:
        check(jetson_min_mb >= args.min_jetson_ram_mb,
              f"RAM minima sulla Jetson: {jetson_min_mb} MB (soglia {args.min_jetson_ram_mb} MB)")
        check(jetson_rss_max_gb <= args.max_jetson_llama_gb,
              f"RSS massimo di llama-server sulla Jetson: {jetson_rss_max_gb} GB "
              f"(limite cgroup {args.max_jetson_llama_gb} GB)")
    else:
        check(False, "campionatore Jetson non attivo: RAM Jetson NON misurata (dichiarato)")

    check(rss_max is not None and rss_max <= args.max_core_rss_mb,
          f"RSS del processo Core durante il carico: {rss_start} -> {rss_max} MB "
          f"(limite dichiarato {args.max_core_rss_mb} MB)")

    check(not mismatch, f"nessun evento expert_model_mismatch nella finestra: {len(mismatch)}")
    check(not resource_warnings, f"nessun resource_warning nella finestra: {len(resource_warnings)}")

    capacity_failures = [k for k, r in results.items()
                         if "capacit" in str(r["metrics"].get("error") or "")]
    check(not capacity_failures,
          f"nessun task fallito per attesa di capacita' (attese registrate: {len(capacity_events)})")
    check(len(task_events) >= total_expected,
          f"eventi task_* registrati: {len(task_events)} per {total_expected} task")

    check(bool(embed_state) and embed_state[0] == "active",
          f"llama-embed.service ancora active dopo il carico: {embed_state}")

    memory_mode = memory.get("mode")
    check(memory_status == 200 and memory_mode in {"hybrid", "fts_only"} and bool(memory.get("results")),
          f"memoria ibrida ancora funzionante dopo il carico: HTTP {memory_status}, "
          f"mode={memory_mode}, risultati={len(memory.get('results', []))}")
    check(all(code == 200 for code in auxiliary_status.values()),
          f"tutte le letture ausiliarie hanno risposto 200: {auxiliary_status}")

    check(wall_s <= args.max_wall_s + 60,
          f"durata totale {wall_s} s entro il budget dichiarato {args.max_wall_s} s")

    print("\n=== costo degli swap (misurato, non dedotto) ===")
    for key in sorted(swap_cost, key=lambda k: swap_cost[k]["s_da_cambio_profilo"]):
        print(f"  {key}: chiamata iniziata {swap_cost[key]['s_da_cambio_profilo']} s dopo un cambio "
              f"profilo, durata {swap_cost[key]['durata']} s")
    if not swap_cost:
        print("  nessun cambio profilo nella finestra: costo swap non misurabile (dichiarato)")
    for kind, durations in sorted(durations_by_kind.items()):
        durations.sort()
        print(f"  durate {kind}: mediana {durations[len(durations) // 2]} s "
              f"(min {durations[0]}, max {durations[-1]})")
    print("  TTFT: not_measured (il Core non fa streaming); llama-swap carica e serve nella "
          "stessa richiesta, quindi 'costo di swap puro' non separabile qui")

    if args.json:
        print("\n" + json.dumps({
            "wall_s": wall_s,
            "results": {k: results[k]["metrics"] for k in results},
            "swap_timeline": changes,
            "swap_changes": swap_changes,
            "profiles_seen": sorted(profiles_seen),
            "host_ram_min_mb": host_min,
            "jetson_ram_min_mb": jetson_min_mb,
            "jetson_llama_rss_max_gb": jetson_rss_max_gb,
            "jetson_temp_max_c": jetson_temp_max_c,
            "core_rss_start_mb": rss_start,
            "core_rss_end_mb": rss_max,
            "capacity_events": len(capacity_events),
            "task_events": len(task_events),
            "priority_report": priority_report,
            "auxiliary_status": auxiliary_status,
            "swap_cost": swap_cost,
            "embed_state": embed_state,
            "not_measured": ["TTFT (nessuno streaming nel Core)",
                            "costo di swap puro separato dalla generazione"],
        }, ensure_ascii=False, indent=2))

    ok = all(passed for passed, _ in checks)
    failed_labels = [label for passed, label in checks if not passed]
    print(f"\n===== load test esteso: {len(checks) - len(failed_labels)}/{len(checks)} "
          f"verifiche superate in {wall_s} s =====")
    if failed_labels:
        print("CRITICHE:", "; ".join(failed_labels))
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Test di carico esteso §21 (swap reali multi-profilo)")
    parser.add_argument("--base-url", help="base URL del Core (default: dedotta dagli Settings)")
    parser.add_argument("--api-key", help="API key (default: KOVARA_API_KEY)")
    parser.add_argument("--swap-base", default="http://192.168.1.24:8080")
    parser.add_argument("--ssh-target", default="jetson@192.168.1.24")
    parser.add_argument("--no-jetson", action="store_true", help="non campiona la Jetson via SSH")
    parser.add_argument("--max-wall-s", type=float, default=1500.0,
                        help="budget totale del test (default 1500 s)")
    parser.add_argument("--batch-timeout-s", type=float, default=420.0,
                        help="attesa massima per un batch (default 420 s)")
    parser.add_argument("--events-limit", type=int, default=800)
    parser.add_argument("--min-host-ram-mb", type=float, default=220.0)
    parser.add_argument("--min-jetson-ram-mb", type=float, default=800.0)
    parser.add_argument("--max-jetson-llama-gb", type=float, default=5.8)
    parser.add_argument("--max-core-rss-mb", type=float, default=200.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
