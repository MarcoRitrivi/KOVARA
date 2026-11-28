#!/usr/bin/env python3
"""Test di carico breve sul percorso reale: coda Core -> Router -> llama-swap (Jetson).

Perche' esiste: il master plan §21 chiede di misurare comportamento sotto carico concorrente.
Questo e' il giro reale (HTTP + coda + gate modelli), non una chiamata diretta ai modelli.

Versione breve concordata con l'operatore (2026-11-25): 4 task, solo General e Coder, ~1 minuto
di Jetson impegnata. Coder e General sono SERVITI DALLO STESSO MODELLO (coder-minicpm5-2b),
quindi qui si misura anche che non ci sia alcuno swap.

Cosa misura davvero:
- ordine di esecuzione rispetto alla priorita' (un taskpriority 9 entra DOPO uno priority 1
  mentre il worker e' occupato: deve passare davanti);
- serializzazione: un solo modello generativo per host -> i task non si sovrappongono;
- swap count: modello servito prima e dopo, confrontato con llama-swap /running;
- coda: attesa per task (started_at - created_at) e durata di esecuzione;
- RAM: minima su questo host e minima sulla Jetson (SSH sola lettura, stesso comando del benchmark);
- RAM del processo Core durante il carico;
- eventi registrati nella finestra del test.

Uso:
    .venv/bin/python scripts/pi_session_key.py run -- .venv/bin/python scripts/load_test_core.py
    .venv/bin/python scripts/load_test_core.py --api-key "$KOVARA_API_KEY" --no-jetson
    .venv/bin/python scripts/load_test_core.py --json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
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

TERMINAL = {"completed", "failed", "cancelled", "needs_review"}

# Priorita' scelte per misurare la coda: C entra PRIMA di B ma con priorita' piu' bassa.
PLAN = [
    {
        "key": "A", "kind": "code", "priority": 3, "max_tokens": 260, "wait_running": True,
        "prompt": "Restituisci solo il codice Python, senza spiegazioni: funzione somma(a, b) "
                  "che restituisce la somma dei due argomenti.",
    },
    {
        "key": "C", "kind": "code", "priority": 1, "max_tokens": 200, "wait_running": False,
        "prompt": "Restituisci solo il codice Python, senza spiegazioni: funzione triplo(n) "
                  "che restituisce n per 3.",
    },
    {
        "key": "B", "kind": "general", "priority": 9, "max_tokens": 300, "wait_running": False,
        "prompt": "Rispondi SOLO con il nome della capitale della Francia, senza frasi.",
    },
    {
        "key": "D", "kind": "general", "priority": 5, "max_tokens": 300, "wait_running": False,
        "prompt": "Rispondi SOLO con il numero di ruote di una bicicletta, senza frasi.",
    },
]

# Priorita' attesa in esecuzione dopo il primo task (il worker e' gia' occupato)
EXPECTED_ORDER_AFTER_FIRST = ["B", "D", "C"]


class HostSampler:
    """RAM/CPU di questo host durante il test (psutil, sola lettura)."""

    def __init__(self, interval_s: float = 2.0) -> None:
        self.interval_s = interval_s
        self.samples: list[dict[str, Any]] = []
        self._stop = False

    async def run(self) -> None:
        while not self._stop:
            self.samples.append({
                "ts": time.time(),
                "ram_available_mb": round(psutil.virtual_memory().available / 1048576.0, 1),
                "cpu_percent": psutil.cpu_percent(),
            })
            await asyncio.sleep(self.interval_s)

    def stop(self) -> None:
        self._stop = True


def epoch(value: Any) -> float | None:
    """Il Core salva i tempi come epoch float: niente parsing di stringhe."""
    if isinstance(value, (int, float)):
        return float(value)
    return None


def core_process_rss_mb() -> tuple[int | None, float | None]:
    """RAM del processo Core reale, letto da /proc (stella stessa logica di core_ctl)."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from core_ctl import find_core

    pid, _ = find_core()
    if pid is None:
        return None, None
    try:
        return pid, psutil.Process(pid).memory_info().rss / 1048576.0
    except (psutil.NoSuchProcess, psutil.AccessError):
        return pid, None


async def served_model(client: httpx.AsyncClient, swap_base: str) -> dict[str, Any]:
    """Modello realmente in RAM sulla Jetson, letto da llama-swap (sola lettura)."""
    try:
        response = await client.get(f"{swap_base}/running", timeout=8.0)
        data = response.json()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    active = data if isinstance(data, list) else data.get("models", data)
    return {"ok": True, "raw": active}


async def main_async(args) -> int:
    api_key = args.api_key or os.environ.get("KOVARA_API_KEY")
    if not api_key:
        print("[load] nessuna API key: usare scripts/pi_session_key.py run -- "
              "o --api-key (non scrivere la chiave in file)")
        return 2

    headers = {"X-API-Key": api_key}
    results: dict[str, dict[str, Any]] = {}
    checks: list[tuple[bool, str]] = []
    host = HostSampler()
    jetson: JetsonSampler | None = None

    async with httpx.AsyncClient(timeout=30.0, verify=args.verify) as client:
        health = await client.get(f"{args.base_url}/health")
        if health.status_code != 200:
            print(f"[load] Core non raggiungibile: {health.status_code}")
            return 1
        before = await served_model(client, args.swap_base)
        print(f"[load] modello servito prima del carico: {json.dumps(before['raw'], ensure_ascii=False)[:160]}")

        host_task = asyncio.create_task(host.run())
        if not args.no_jetson:
            jetson = JetsonSampler(args.ssh_target)
            jetson.start()

        started_wall = time.time()
        order_sent: list[str] = []
        for step in PLAN:
            payload = {
                "kind": step["kind"],
                "prompt": step["prompt"],
                "priority": step["priority"],
                "max_tokens": step["max_tokens"],
                "metadata": {"source": "load_test_core", "key": step["key"]},
            }
            response = await client.post(f"{args.base_url}/tasks", json=payload, headers=headers)
            body = response.json()
            data = body.get("task") or body
            results[step["key"]] = {
                "id": data.get("id") or data.get("task_id"),
                "kind": step["kind"],
                "priority": step["priority"],
                "task": data,
                "enqueued_at": time.time(),
            }
            order_sent.append(step["key"])
            print(f"[load] inviato {step['key']}: kind={step['kind']} priority={step['priority']} "
                  f"id={results[step['key']]['id']} stato={data.get('status')}")

            if step["wait_running"]:
                # attende che QUESTO task sia in esecuzione: il worker deve essere occupato
                # quando entrano i task successivi, cosi' la priorita' e' l'unica differenza
                key = step["key"]
                for _ in range(args.timeout_polls):
                    body = (await client.get(
                        f"{args.base_url}/tasks/{results[key]['id']}", headers=headers)).json()
                    task = body.get("task") or body
                    results[key]["task"] = task
                    if task.get("status") == "running":
                        print(f"[load] {key} in esecuzione: ora invio i task in coda")
                        break
                    await asyncio.sleep(0.5)
                else:
                    print(f"[load] {key} non e' passato a running: il test di priorita' non e' valido")

        # attesa del completamento di tutti
        deadline = started_wall + args.timeout_s
        while time.time() < deadline:
            pending = [k for k, r in results.items() if r["task"].get("status") not in TERMINAL]
            if not pending:
                break
            for key in pending:
                body = (await client.get(f"{args.base_url}/tasks/{results[key]['id']}", headers=headers)).json()
                results[key]["task"] = body.get("task") or body
            await asyncio.sleep(1.0)

        after = await served_model(client, args.swap_base)
        events = await client.get(
            f"{args.base_url}/events?limit={args.events_limit}", headers=headers
        )
        summary_resp = await client.get(f"{args.base_url}/metrics/summary", headers=headers)
        status_resp = await client.get(f"{args.base_url}/status", headers=headers)
        settings_resp = await client.get(f"{args.base_url}/settings", headers=headers)
        core_pid, core_rss_mb = core_process_rss_mb()
        print(f"[load] processo Core: pid={core_pid} rss={round(core_rss_mb, 1) if core_rss_mb else '?'} MB")

    host.stop()
    await asyncio.sleep(0.2)
    host_task.cancel()
    if jetson:
        # JetsonSampler e' un Thread daemon: ora join() funziona (in benchmark_experts.py
        # l'attributo si chiama _stop_event per non coprire Thread._stop)
        jetson.stop()
        jetson.join(timeout=15)

    elapsed = time.time() - started_wall

    # --- calcolo per task
    print("\n=== task ===")
    for key in [s["key"] for s in PLAN]:
        record = results[key]
        task = record["task"]
        raw_result = task.get("result")
        result: dict[str, Any] = {}
        if isinstance(raw_result, str) and raw_result.strip():
            try:
                result = json.loads(raw_result)
            except json.JSONDecodeError:
                result = {}
        elif isinstance(raw_result, dict):
            result = raw_result
        created = epoch(task.get("created_at"))
        started = epoch(task.get("started_at"))
        finished = epoch(task.get("finished_at"))
        queue_wait = (started - created) if (created is not None and started is not None) else None
        duration = (finished - started) if (started is not None and finished is not None) else None
        tokens = task.get("completion_tokens")
        record["metrics"] = {
            "status": task.get("status"),
            "priority": record["priority"],
            "kind": record["kind"],
            "expert": task.get("expert") or task.get("requested_expert"),
            "served_model": task.get("model_served") or result.get("model_served"),
            "queue_wait_s": round(queue_wait, 2) if queue_wait is not None else None,
            "duration_s": round(duration, 2) if duration is not None else None,
            "elapsed_ms": task.get("elapsed_ms"),
            "completion_tokens": tokens,
            "prompt_tokens": task.get("prompt_tokens"),
            "tokens_per_s": round(tokens / duration, 2) if (tokens and duration) else None,
            "degraded": result.get("degraded") or task.get("error"),
            "started_epoch": started,
            "finished_epoch": epoch(task.get("finished_at")),
            "call_start_epoch": (
                epoch(task.get("finished_at")) - (task.get("elapsed_ms") or 0) / 1000.0
                if epoch(task.get("finished_at")) and task.get("elapsed_ms") else None
            ),
        }
        print(f"  {key}: {json.dumps(record['metrics'], ensure_ascii=False)}")

    executed_order = sorted(
        (k for k in results if results[k]["metrics"]["started_epoch"]),
        key=lambda k: results[k]["metrics"]["started_epoch"],
    )
    order_after_first = [k for k in executed_order[1:]]
    print(f"\nordine di invio: {' '.join(order_sent)}")
    print(f"ordine di esecuzione: {' '.join(executed_order)}")
    print(f"atteso dopo il primo: {' '.join(EXPECTED_ORDER_AFTER_FIRST)}")

    hub = None
    try:
        hub = settings_resp.json().get("dashboard", {}).get("hub")
    except Exception:  # noqa: BLE001
        pass

    host_min = min((s["ram_available_mb"] for s in host.samples), default=None)
    # JetsonSampler (stesso del benchmark) riporta valori in kB: convertiti qui, mb = kb/1024
    jetson_min_mb = None
    jetson_rss_max_kb = None
    jetson_temp_max_mc = None
    jetson_load_max = None
    if jetson and jetson.samples:
        jetson_min_mb = round(min(s["mem_available_kb"] for s in jetson.samples) / 1024.0, 1)
        jetson_rss_max_kb = max(s["llama_rss_kb"] for s in jetson.samples)
        jetson_temp_max_mc = max(s["temp_max_mc"] for s in jetson.samples)
        jetson_load_max = max(s["load1"] for s in jetson.samples)

    events_body = []
    try:
        events_body = events.json().get("events", [])
    except Exception:  # noqa: BLE001
        pass
    window_events = [e for e in events_body if (e.get("ts") or 0) >= started_wall]
    task_events = [e for e in window_events if str(e.get("type", "")).startswith("task_")]
    mismatch = [e for e in window_events if e.get("type") == "expert_model_mismatch"]

    completed = [k for k in results if results[k]["metrics"]["status"] == "completed"]
    degraded = [k for k in results if results[k]["metrics"]["degraded"]]
    failed = [k for k in results if results[k]["metrics"]["status"] not in {"completed"}]

    models_served = {results[k]["metrics"]["served_model"] for k in results}
    before_model = json.dumps(before.get("raw"), ensure_ascii=False, sort_keys=True)
    after_model = json.dumps(after.get("raw"), ensure_ascii=False, sort_keys=True)

    # Finestra reale di chiamata al modello: [finished - elapsed_ms, finished].
    # Il claim puo' essere molto prima: usare started_at direbbe "sovrapposizione" quando
    # il modello stava in realta' servendo un solo task.
    windows = sorted(
        (results[k]["metrics"]["call_start_epoch"], results[k]["metrics"]["finished_epoch"], k)
        for k in results if results[k]["metrics"]["call_start_epoch"]
    )
    overlaps = []
    for previous, current in zip(windows, windows[1:]):
        if current[0] < previous[1] - 0.2:
            overlaps.append(f"{previous[2]} e {current[2]}")
    print("finestre di chiamata al modello (ns, in ms):")
    for start, end, key in windows:
        print(f"  {key}: {round((end - start) * 1000)} ms")

    waiting_events = [e for e in window_events if e.get("type") == "task_waiting_capacity"]

    def check(ok: bool, label: str) -> None:
        checks.append((ok, label))
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}")

    print("\n=== verifiche ===")
    check(len(completed) == len(PLAN), f"tutti i task completati: {len(completed)}/{len(PLAN)}")
    check(not failed, f"nessun task fallito o incompleto: {len(failed)}")
    check(order_after_first == EXPECTED_ORDER_AFTER_FIRST,
          f"priorita' rispettata dalla coda: eseguito {' '.join(order_after_first)} "
          f"(atteso {' '.join(EXPECTED_ORDER_AFTER_FIRST)})")
    check(not overlaps,
          f"nessuna sovrapposizione di chiamata al modello (lock di host: 1 modello generativo "
          f"per volta): {'; '.join(overlaps) if overlaps else 'nessuna'}")
    check(len(models_served - {None}) <= 1,
          f"modello servito unico per Coder e General: {sorted(m for m in models_served if m)}")
    check(before_model == after_model,
          "nessuno swap di modello durante il carico (llama-swap /running identico prima/dopo)")
    check(not mismatch, f"nessun evento expert_model_mismatch nella finestra: {len(mismatch)}")
    check(host_min is not None and host_min > args.min_host_ram_mb,
          f"RAM minima su questo host: {host_min} MB (soglia dichiarato {args.min_host_ram_mb} MB)")
    if jetson:
        check(jetson_min_mb is not None and jetson_min_mb > args.min_jetson_ram_mb,
              f"RAM minima sulla Jetson: {jetson_min_mb} MB (soglia dichiarato {args.min_jetson_ram_mb} MB)")
        check(jetson_rss_max_kb is not None and jetson_rss_max_kb / 1048576.0 < args.max_jetson_llama_gb,
              f"RSS massimo di llama-server sulla Jetson: {round(jetson_rss_max_kb / 1048576.0, 2)} GB "
              f"(limite cgroup dichiarato {args.max_jetson_llama_gb} GB)")
    check(core_rss_mb is not None and core_rss_mb < args.max_core_rss_mb,
          f"RAM del processo Core durante il carico: {core_rss_mb} MB (limite dichiarato {args.max_core_rss_mb} MB)")
    check(len(task_events) >= 4 * 3, f"eventi task_* registrati nella finestra: {len(task_events)}")

    if degraded:
        print(f"  [NOTA] task con content dichiarato degradato: {degraded} "
              "(budget token esaurito in reasoning_content: limite noto di MiniCPM5-2B)")

    summary = {
        "wall_time_s": round(elapsed, 1),
        "tasks": {k: results[k]["metrics"] for k in results},
        "task_ids": {k: results[k]["id"] for k in results},
        "executed_order": executed_order,
        "expected_order_after_first": EXPECTED_ORDER_AFTER_FIRST,
        "waiting_capacity_events": len(waiting_events),
        "model_call_windows_ms": {
            key: round((end - start) * 1000) for start, end, key in windows
        },
        "served_model_before": before.get("raw"),
        "served_model_after": after.get("raw"),
        "host_samples": len(host.samples),
        "host_ram_min_mb": host_min,
        "jetson_samples": len(jetson.samples) if jetson else 0,
        "jetson_ram_min_mb": jetson_min_mb,
        "jetson_llama_rss_max_gb": round(jetson_rss_max_kb / 1048576.0, 2) if jetson_rss_max_kb else None,
        "jetson_temp_max_mc": jetson_temp_max_mc,
        "jetson_load1_max": jetson_load_max,
        "core_rss_mb": core_rss_mb,
        "hub": hub,
        "events_in_window": len(window_events),
        "task_events": len(task_events),
        "checks_passed": sum(1 for ok, _ in checks if ok),
        "checks_total": len(checks),
    }

    if args.json:
        print("\n" + json.dumps(summary, ensure_ascii=False))

    ok = all(ok for ok, _ in checks)
    print(f"\n===== load test: {summary['checks_passed']}/{summary['checks_total']} verifiche superate "
          f"in {summary['wall_time_s']} s =====")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Test di carico breve sul percorso reale del Core")
    parser.add_argument("--base-url", help="base URL del Core (default: dedotta dagli Settings, https se il certificato esiste)")
    parser.add_argument("--api-key", help="API key (default: variabile KOVARA_API_KEY)")
    parser.add_argument("--swap-base", default="http://192.168.1.24:8080")
    parser.add_argument("--ssh-target", default="jetson@192.168.1.24")
    parser.add_argument("--no-jetson", action="store_true", help="non campiona la Jetson via SSH")
    parser.add_argument("--timeout-s", type=float, default=420.0)
    parser.add_argument("--timeout-polls", type=int, default=60)
    parser.add_argument("--events-limit", type=int, default=400)
    parser.add_argument("--min-host-ram-mb", type=float, default=220.0)
    parser.add_argument("--min-jetson-ram-mb", type=float, default=800.0)
    parser.add_argument("--max-jetson-llama-gb", type=float, default=5.8)
    parser.add_argument("--max-core-rss-mb", type=float, default=200.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    # trasporto reale del Core: https se esiste il certificato locale, altrimenti http
    settings = Settings.load()
    base, verify = settings.client_targets()[0]
    if args.base_url:
        base = args.base_url.rstrip("/")
        ca = settings.tls_ca_file()
        verify = str(ca) if (base.startswith("https") and ca) else True
    args.base_url = base
    args.verify = verify
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
