#!/usr/bin/env python3
"""Prova end-to-end del tool calling (master plan §29, criterio 7).

Differenza rispetto a scripts/benchmark_experts.py: qui lo strumento proposto
dall'esperto NON viene eseguito dallo script. Il ciclo e' in tre passi reali:

  1. ask   -> il Core invia il task all'esperto con gli strumenti disponibili e
              restituisce la tool call proposta (testo strutturato, nessuna esecuzione)
  2.       -> il coordinatore (Pi) esegue lo strumento con i suoi strumenti autorizzati
              e scrive il risultato in un file JSON
  3. feed  -> il risultato viene rimandato all'esperto, che deve usarlo per rispondere

La risposta finale deve contenere dati che solo l'esecuzione reale poteva produrre,
altrimenti la prova fallisce.

Autenticazione: richiede KOVARA_API_KEY nell'ambiente. Il modo previsto per fornirla
senza leggere file di chiavi e':

  .venv/bin/python scripts/pi_session_key.py run -- .venv/bin/python scripts/test_pi_toolcall_loop.py ask
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from core.config import Settings  # noqa: E402

_STATE = Settings.load()
_DEFAULT_BASE, _VERIFY = _STATE.client_targets()[0]
STATE_FILE = Path("/tmp/kovara-loop-state.json")
BASE_URL = os.environ.get("KOVARA_CORE_URL", _DEFAULT_BASE).rstrip("/")
VERIFY = _VERIFY if BASE_URL == _DEFAULT_BASE else True
PROMPT = (
    "Devi usare lo strumento disponibile per rispondere, non inventare. "
    "Elenco dei file Python nella cartella core/ di questo progetto: richiama lo strumento "
    "list_core_files con path 'core' e, quando ricevi il risultato, scrivi quanti file sono "
    "e i loro nomi esatti."
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_core_files",
            "description": "Elenca i file .py di una cartella del progetto KOVARA.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "cartella, es. 'core'"}},
                "required": ["path"],
            },
        },
    }
]


def _client() -> httpx.Client:
    key = os.environ.get("KOVARA_API_KEY", "").strip()
    if not key:
        print("[toolcall-loop] KOVARA_API_KEY non impostata: usa scripts/pi_session_key.py run --",
              file=sys.stderr)
        raise SystemExit(2)
    return httpx.Client(base_url=BASE_URL, headers={"X-API-Key": key}, timeout=180.0, verify=VERIFY)


def _submit(client: httpx.Client, prompt: str, kind: str, expert: str,
            tools: list | None, max_tokens: int) -> dict:
    body = {"kind": kind, "prompt": prompt, "expert": expert, "max_tokens": max_tokens}
    if tools:
        body["tools"] = tools
    response = client.post("/tasks", json=body)
    if response.status_code >= 400:
        print(f"[toolcall-loop] POST /tasks -> {response.status_code}: {response.text[:300]}",
              file=sys.stderr)
        raise SystemExit(1)
    payload = response.json()
    task_id = payload["task"]["id"]
    print(f"[toolcall-loop] task inviato id={task_id} created={payload.get('created')}")
    for _ in range(120):
        task = client.get(f"/tasks/{task_id}").json()["task"]
        if task["status"] in ("completed", "failed", "needs_review", "cancelled"):
            break
        time.sleep(2.0)
    else:
        print(f"[toolcall-loop] timeout: task ancora in stato {task['status']}", file=sys.stderr)
        raise SystemExit(1)
    if task["status"] != "completed":
        print(f"[toolcall-loop] task {task['status']}: {task.get('error')}", file=sys.stderr)
        raise SystemExit(1)
    return task


def _result_of(task: dict) -> dict:
    raw = task.get("result")
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"content": raw}
    return raw or {}


def cmd_ask(args: argparse.Namespace) -> int:
    with _client() as client:
        task = _submit(client, PROMPT, "code", "coder", TOOLS, args.max_tokens)
    result = _result_of(task)
    calls = result.get("tool_calls") or []
    print(f"[toolcall-loop] modello_servito={result.get('model_served')}")
    print(f"[toolcall-loop] tool_calls_source={result.get('tool_calls_source')} "
          f"finish_reason={result.get('finish_reason')} degraded={result.get('degraded')}")
    if not calls:
        print("[toolcall-loop] NESSUNA tool call proposta: la prova non puo' proseguire", file=sys.stderr)
        print(f"[toolcall-loop] content: {result.get('content', '')[:400]}")
        return 1
    print("[toolcall-loop] TOOL CALL PROPOSTA DALL'ESPERTO (da eseguire con gli strumenti di Pi):")
    print(json.dumps(calls, indent=2, ensure_ascii=False))
    STATE_FILE.write_text(json.dumps({"task_id": task["id"], "calls": calls,
                                      "model_served": result.get("model_served")},
                                     ensure_ascii=False), encoding="utf-8")
    print(f"[toolcall-loop] stato salvato in {STATE_FILE}")
    return 0


def cmd_feed(args: argparse.Namespace) -> int:
    if not STATE_FILE.exists():
        print("[toolcall-loop] nessun stato: eseguire prima ask", file=sys.stderr)
        return 1
    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    payload = Path(args.result_file).read_text(encoding="utf-8").strip()
    proposal = json.dumps(state["calls"], ensure_ascii=False)
    prompt = (
        PROMPT
        + "\n\nTool chiamata che hai proposto:\n" + proposal
        + "\n\nRisultato reale dello strumento (eseguito dal coordinatore):\n" + payload
        + "\n\nOra rispondi usando SOLO questo risultato: numero di file e nomi esatti."
    )
    with _client() as client:
        task = _submit(client, prompt, "code", "coder", None, args.max_tokens)
    result = _result_of(task)
    content = (result.get("content") or "").strip()
    print(f"[toolcall-loop] secondo task id={task['id']} finish_reason={result.get('finish_reason')} "
          f"degraded={result.get('degraded')}")
    print("[toolcall-loop] RISPOSTA FINALE:")
    print(content if content else "(content vuoto)")
    if result.get("reasoning"):
        print(f"[toolcall-loop] reasoning: {len(result['reasoning'])} caratteri")

    try:
        data = json.loads(payload)
        names = [item["name"] if isinstance(item, dict) else str(item) for item in data.get("files", [])]
    except Exception as exc:  # noqa: BLE001
        print(f"[toolcall-loop] risultato non parseggiabile: {exc}", file=sys.stderr)
        return 1
    low = content.lower()
    found = [n for n in names if n.lower() in low]
    counts_ok = str(len(names)) in content
    print(f"[toolcall-loop] nomi reali citati: {len(found)}/{len(names)} | conteggio presente: {counts_ok}")
    ok = counts_ok and len(found) >= max(1, int(len(names) * 0.6))
    print(f"[toolcall-loop] esito: {'PASS' if ok else 'FAIL'} "
          f"(la risposta usa dati prodotti solo dall'esecuzione reale dello strumento)")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="prova end-to-end tool calling KOVARA")
    # 1500 token: con MiniCPM5-2B un budget piu basso viene esaurito nel reasoning
    # e la tool call non arriva (misurato il 2026-11-24 con 600 token)
    parser.add_argument("--max-tokens", type=int, default=1500)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ask", help="invia il task e stampa la tool call proposta").set_defaults(func=cmd_ask)
    feed = sub.add_parser("feed", help="restituisci il risultato eseguito e verifica la risposta")
    feed.add_argument("--result-file", required=True, help="JSON con l'output reale dello strumento")
    feed.set_defaults(func=cmd_feed)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
