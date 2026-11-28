#!/usr/bin/env python3
"""Benchmark comparativi degli esperti KOVARA (master plan §21).

Misura, per ogni modello candidato servito da llama-swap sulla Jetson:

- swap/caricamento: tempo del primo token della richiesta di warm-up
- TTFT e token/s in generazione (richieste in streaming, lato client)
- tok/s e prompt/s dichiarati dal server (campo `timings` di llama-server)
- latenza totale, token prompt/output
- RAM libera, RSS dei llama-server (delta sul baseline Nomic), load CPU
- assorbimento (ina3221 VDD_IN) e temperatura massima dei thermal zone
- qualita': ragionamento aritmetico con risposta attesa, coding (ast.parse)
- tool calling con ESECUZIONE REALE degli strumenti e verifica del round-trip
- stabilita': errori HTTP e dispersione dei token/s fra le prove

Regole rispettate:
- nessun segreto nel codice e nei comandi (nessuna API key: llama-swap 8080 non la usa)
- `llama-embed.service` (Nomic, 8081) non viene toccato: solo letture SSH e 8080
- nessuno swap manuale: llama-swap carica/scarica da solo, il teardown scarica tutto
- il codice generato dai modelli NON viene eseguito: solo `ast.parse`

Uso:
    .venv/bin/python scripts/benchmark_experts.py                 # 3 candidati base
    .venv/bin/python scripts/benchmark_experts.py --include-alternatives
    .venv/bin/python scripts/benchmark_experts.py --trials 1 --only tools-lfm3-1.7b
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import statistics
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent

SWAP_BASE = "http://192.168.1.24:8080"
SSH_TARGET = "jetson@192.168.1.24"

BASE_MODELS = ["general-lfm25", "coder-minicpm5-2b", "tools-lfm3-1.7b"]
ALTERNATIVE_MODELS = ["qwen3.8-4b-distill", "spark-x2.6-4b"]

SYSTEM_PROMPT = (
    "Sei KOVARA. Rispondi in italiano, in modo preciso e conciso. "
    "Non aggiungere premesse o scuse."
)

# --- Prompt fissi: stessi per ogni modello e per ogni run, cosi' i numeri sono confrontabili.

PROMPT_REASONING = (
    "Un host ha 7,4 GiB di RAM unificata. Un modello generativo occupera' 4,97 GiB "
    "e un servizio di embeddings 0,48 GiB. Quanta RAM libera resta in GiB dopo averli "
    "caricati entrambi? Un modello da 1,56 GiB puo' essere caricato senza swap? "
    "Rispondi in massimo 60 parole con un solo numero e una conclusione (sì o no)."
)
REASONING_EXPECTED = ["1,95", "1.95"]

PROMPT_CODING = (
    "Scrivi in Python 3 una sola funzione `somma_quadrate(nums)` che restituisce la "
    "somma dei quadrati degli elementi di una lista di numeri. Solo la funzione, "
    "senza commenti, senza esempi, senza testo fuori dal codice."
)
CODING_FUNCTION = "somma_quadrate"

PROMPT_TOOLS = (
    "Usa gli strumenti disponibili. Calcola la somma 21+21 con lo strumento "
    "add_numbers e leggi la temperatura di Roma con lo strumento get_weather. "
    "Poi riporta i due valori in una riga."
)
TOOLS_EXPECTED = ["42", "24"]

TOOLS_SPEC = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Restituisce la temperatura in gradi Celsius di una citta.",
            "parameters": {
                "type": "object",
                "properties": {
                    "citta": {"type": "string", "description": "Nome della citta, es. Roma"}
                },
                "required": ["citta"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_numbers",
            "description": "Restituisce la somma di due numeri.",
            "parameters": {
                "type": "object",
                "properties": {
                    "a": {"type": "number", "description": "Primo addendo"},
                    "b": {"type": "number", "description": "Secondo addendo"},
                },
                "required": ["a", "b"],
            },
        },
    },
]

# --- Esecuzione reale degli strumenti: strumenti veri, definiti qui, non descritti e basta.

WEATHER_FIXTURE = {"roma": 24, "milano": 18, "tokyo": 9}


def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Esegue davvero lo strumento e restituisce il risultato che viene rimandato al modello."""
    if name == "get_weather":
        city = str(arguments.get("citta") or arguments.get("city") or "").strip().lower()
        if city in WEATHER_FIXTURE:
            result: dict[str, Any] = {"citta": city, "temperatura_c": WEATHER_FIXTURE[city]}
        else:
            result = {"error": f"citta non disponibile: {city or '(missing)'}"}
    elif name == "add_numbers":
        try:
            a = float(arguments.get("a"))  # type: ignore[arg-type]
            b = float(arguments.get("b"))  # type: ignore[arg-type]
            result = {"somma": a + b}
        except (TypeError, ValueError) as exc:
            result = {"error": f"argomento non numerico: {exc}"}
    else:
        result = {"error": f"strumento sconosciuto: {name}"}
    return {"name": name, "arguments": arguments, "result": result, "executed": "error" not in result}


# --- Strumenti di misura

JETSON_SAMPLE_CMD = r"""
export LC_ALL=C
while :; do
  ts=$(date +%s.%3N)
  mem=$(awk '/MemAvailable/{print $2}' /proc/meminfo)
  rss=$(ps -o rss= -C llama-server | awk '{s+=$1} END {printf "%d", s+0}')
  n=$(pgrep -c -x llama-server)
  load=$(cut -d" " -f1 /proc/loadavg)
  d=$(ls -d /sys/bus/i2c/drivers/ina3221/*/hwmon/* 2>/dev/null | head -1)
  v=$(cat "$d/in1_input" 2>/dev/null || echo 0)
  c=$(cat "$d/curr1_input" 2>/dev/null || echo 0)
  power=$(awk -v v="$v" -v c="$c" 'BEGIN{printf "%.1f", v*c/1000000}')
  tmax=$(for z in /sys/class/thermal/thermal_zone*/temp; do cat "$z" 2>/dev/null; done | sort -rn | head -1)
  echo "$ts $mem $rss $n $load $power $tmax"
  sleep 2
done
"""


class JetsonSampler(threading.Thread):
    """Campiona RAM/RSS/CPU/temperatura/assorbimento sulla Jetson ogni 2 s via SSH (sola lettura)."""

    def __init__(self, target: str = SSH_TARGET, interval_note: str = "2s") -> None:
        super().__init__(daemon=True)
        self.target = target
        self.samples: list[dict[str, Any]] = []
        self._proc: subprocess.Popen[bytes] | None = None
        self._stop_event = threading.Event()
        self.error: str | None = None
        self.stderr_tail = ""
        self.raw_first_line: str | None = None
        self.interval_note = interval_note

    def run(self) -> None:
        try:
            self._proc = subprocess.Popen(
                ["ssh", "-o", "ServerAliveInterval=5", self.target, JETSON_SAMPLE_CMD],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=False,
            )
        except OSError as exc:
            self.error = f"ssh non avviato: {exc}"
            return
        assert self._proc.stdout is not None
        while not self._stop_event.is_set():
            line = self._proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").strip()
            if self.raw_first_line is None and text:
                self.raw_first_line = text
            parts = text.split()
            if len(parts) != 7:
                self.error = f"campione non interpretabile: {text[:120]}"
                continue
            try:
                self.samples.append(
                    {
                        "ts": float(parts[0]),
                        "mem_available_kb": int(parts[1]),
                        "llama_rss_kb": int(parts[2]),
                        "llama_servers": int(parts[3]),
                        "load1": float(parts[4].replace(",", ".")),
                        "power_w": float(parts[5].replace(",", ".")),
                        "temp_max_mc": int(parts[6]),
                    }
                )
            except ValueError:
                self.error = f"valori non numerici nel campione: {text[:120]}"

    def mark(self) -> int:
        return len(self.samples)

    def stop(self) -> None:
        # Nome _stop_event, non _stop: Thread._stop e' un metodo interno di threading e
        # un attributo con lo stesso nome lo copre (crash reale su join():
        # "TypeError: 'Event' object is not callable", misurato il 2026-11-25).
        self._stop_event.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._proc and self._proc.stderr is not None:
            try:
                self.stderr_tail = self._proc.stderr.read(2048).decode("utf-8", "replace").strip()[-400:]
            except OSError:
                self.stderr_tail = ""

    def window(self, start_index: int, end_index: int) -> dict[str, Any]:
        """Finestra di campionamento per INDICI del campionatore stesso:
        evita di correlare orologi di due macchine diverse."""
        sel = self.samples[start_index:max(start_index, end_index)]
        if not sel:
            return {"samples": 0}
        return {
            "samples": len(sel),
            "span_s": round(sel[-1]["ts"] - sel[0]["ts"], 1),
            "mem_available_min_mb": round(min(s["mem_available_kb"] for s in sel) / 1024, 1),
            "llama_rss_max_mb": round(max(s["llama_rss_kb"] for s in sel) / 1024, 1),
            "llama_servers_max": max(s["llama_servers"] for s in sel),
            "load1_max": round(max(s["load1"] for s in sel), 2),
            "power_w_avg": round(sum(s["power_w"] for s in sel) / len(sel), 2),
            "power_w_max": round(max(s["power_w"] for s in sel), 2),
            "temp_max_c": round(max(s["temp_max_mc"] for s in sel) / 1000, 1),
        }


def ssh_run(target: str, command: str, timeout: int = 15) -> str:
    try:
        proc = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=8", target, command],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"ERRORE SSH: {exc}"
    out = (proc.stdout or "").strip()
    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        return f"{out} (rc={proc.returncode}) {err}".strip()
    return out


# --- Client OpenAI-compatibile con misura in streaming

@dataclass
class ChatMeasure:
    model_served: str | None = None
    content: str = ""
    reasoning: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    system_fingerprint: str | None = None
    ttft_s: float | None = None
    total_s: float = 0.0
    chunks: int = 0
    client_tok_s: float | None = None
    server_gen_tok_s: float | None = None
    server_prompt_tok_s: float | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = {
            "model_served": self.model_served,
            "finish_reason": self.finish_reason,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "ttft_s": None if self.ttft_s is None else round(self.ttft_s, 3),
            "total_s": round(self.total_s, 3),
            "chunks": self.chunks,
            "system_fingerprint": self.system_fingerprint,
            "client_tok_s": None if self.client_tok_s is None else round(self.client_tok_s, 2),
            "server_gen_tok_s": None if self.server_gen_tok_s is None else round(self.server_gen_tok_s, 2),
            "server_prompt_tok_s": None if self.server_prompt_tok_s is None else round(self.server_prompt_tok_s, 2),
            "content_chars": len(self.content),
            "reasoning_chars": len(self.reasoning),
            "tool_calls": self.tool_calls,
            "error": self.error,
        }
        return data


def chat_stream(
    client: httpx.Client,
    base_url: str,
    model_id: str,
    messages: list[dict[str, Any]],
    max_tokens: int,
    temperature: float = 0.2,
    tools: list[dict[str, Any]] | None = None,
    timeout_s: int = 420,
) -> ChatMeasure:
    payload: dict[str, Any] = {
        "model": model_id,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        payload["tools"] = tools

    m = ChatMeasure()
    t0 = time.monotonic()
    first_at: float | None = None
    last_at: float | None = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    calls_by_index: dict[int, dict[str, Any]] = {}

    try:
        with client.stream(
            "POST",
            f"{base_url.rstrip('/')}/v1/chat/completions",
            json=payload,
            timeout=httpx.Timeout(timeout_s, connect=15.0),
        ) as response:
            if response.status_code != 200:
                body = response.read().decode("utf-8", "replace")
                m.error = f"HTTP {response.status_code}: {body[:300]}"
                m.total_s = time.monotonic() - t0
                return m
            for line in response.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                now = time.monotonic()
                m.model_served = obj.get("model") or m.model_served
                m.system_fingerprint = obj.get("system_fingerprint") or m.system_fingerprint
                if obj.get("usage"):
                    usage = obj["usage"]
                    m.prompt_tokens = usage.get("prompt_tokens", m.prompt_tokens)
                    m.completion_tokens = usage.get("completion_tokens", m.completion_tokens)
                timings = obj.get("timings") or {}
                if timings.get("predicted_per_second"):
                    m.server_gen_tok_s = float(timings["predicted_per_second"])
                if timings.get("prompt_per_second"):
                    m.server_prompt_tok_s = float(timings["prompt_per_second"])
                for choice in obj.get("choices") or []:
                    if choice.get("finish_reason"):
                        m.finish_reason = choice["finish_reason"]
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        if first_at is None:
                            first_at = now
                        content_parts.append(delta["content"])
                        m.chunks += 1
                    if delta.get("reasoning_content"):
                        if first_at is None:
                            first_at = now
                        reasoning_parts.append(delta["reasoning_content"])
                        m.chunks += 1
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index", 0))
                        slot = calls_by_index.setdefault(idx, {"id": None, "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                        if first_at is None:
                            first_at = now
                last_at = now
    except (httpx.HTTPError, OSError) as exc:
        m.error = f"{type(exc).__name__}: {exc}"

    m.content = "".join(content_parts)
    m.reasoning = "".join(reasoning_parts)
    for idx in sorted(calls_by_index):
        slot = calls_by_index[idx]
        raw_args = slot["arguments"]
        try:
            args = json.loads(raw_args) if raw_args else {}
            if not isinstance(args, dict):
                args = {"value": args}
        except json.JSONDecodeError:
            args = {"_raw": raw_args, "_parse_error": True}
        m.tool_calls.append(
            {
                "id": slot["id"] or f"call_{idx}",
                "type": "function",
                "function": {"name": slot["name"], "arguments": args},
            }
        )
    m.total_s = (last_at or time.monotonic()) - t0
    if first_at is not None:
        m.ttft_s = first_at - t0
        span = (last_at or first_at) - first_at
        tokens = m.completion_tokens or m.chunks
        if span > 0 and tokens:
            m.client_tok_s = tokens / span
    return m


# --- Batterie di test

def test_reasoning(client: httpx.Client, base_url: str, model_id: str, max_tokens: int) -> dict[str, Any]:
    res = chat_stream(
        client,
        base_url,
        model_id,
        [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": PROMPT_REASONING}],
        max_tokens=max_tokens,
    )
    text = res.content or res.reasoning
    data = res.as_dict()
    data["answer_excerpt"] = text[:300]
    data["expected_value_found"] = any(v in text for v in REASONING_EXPECTED)
    return data


CODE_BLOCK_RE = re.compile(r"```(?:python|py)?\s*(.*?)```", re.S)


def test_coding(client: httpx.Client, base_url: str, model_id: str, max_tokens: int) -> dict[str, Any]:
    res = chat_stream(
        client,
        base_url,
        model_id,
        [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": PROMPT_CODING}],
        max_tokens=max_tokens,
    )
    text = res.content or res.reasoning
    blocks = CODE_BLOCK_RE.findall(text)
    fence_closed = bool(blocks)
    if blocks:
        snippet = blocks[0].strip()
    else:
        # fence non chiuso: il modello ha scritto il codice senza chiudere il blocco
        snippet = text.strip()
        snippet = re.sub(r"^```[A-Za-z0-9]*\s*", "", snippet)
        snippet = re.sub(r"\s*```$", "", snippet)
    data = res.as_dict()
    data["fence_closed"] = fence_closed
    data["snippet_chars"] = len(snippet)
    data["snippet_excerpt"] = snippet[:200]
    # Nessuna esecuzione del codice generato: solo analisi sintattica.
    try:
        tree = ast.parse(snippet)
        data["syntax_ok"] = True
        funcs = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
        data["functions"] = funcs
        data["has_required_function"] = CODING_FUNCTION in funcs
    except SyntaxError as exc:
        data["syntax_ok"] = False
        data["syntax_error"] = str(exc)
        data["has_required_function"] = False
    return data


def test_tool_calling(
    client: httpx.Client,
    base_url: str,
    model_id: str,
    max_tokens: int,
    max_rounds: int = 3,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": PROMPT_TOOLS},
    ]
    rounds: list[dict[str, Any]] = []
    first: ChatMeasure | None = None
    final_text = ""
    emitted = 0
    executed = 0
    parse_sources: list[str] = []

    for _ in range(max_rounds):
        res = chat_stream(client, base_url, model_id, messages, max_tokens=max_tokens, tools=TOOLS_SPEC)
        if first is None:
            first = res
        calls = list(res.tool_calls)
        source: str | None = "server_openai_tool_calls" if calls else None
        if not calls and res.content:
            calls = parse_content_tool_calls(res.content)
            source = "xml_parser" if calls else None
        source = source or "nessuno"
        round_info: dict[str, Any] = {
            "request": res.as_dict(),
            "call_source": source,
            "calls": calls,
            "executions": [],
        }
        if res.error:
            round_info["error"] = res.error
        if not calls:
            final_text = res.content or res.reasoning
            rounds.append(round_info)
            break
        emitted += len(calls)
        if source not in parse_sources:
            parse_sources.append(source)
        for call in calls:
            fn = call.get("function") or {}
            out = execute_tool(fn.get("name", ""), fn.get("arguments") or {})
            out["id"] = call.get("id")
            round_info["executions"].append(out)
            if out["executed"]:
                executed += 1
        messages.append(
            {
                "role": "assistant",
                "content": res.content or "",
                "tool_calls": calls,
            }
        )
        for out in round_info["executions"]:
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": out["id"],
                    "content": json.dumps(out["result"], ensure_ascii=False),
                }
            )
        continue

    data = (first or ChatMeasure(error="nessuna richiesta")).as_dict()
    data["rounds"] = rounds
    data["tool_calls_emitted"] = emitted
    data["tool_calls_executed"] = executed
    data["call_source"] = parse_sources[0] if parse_sources else "nessuno"
    data["final_answer"] = final_text[:300]
    data["roundtrip_verified"] = executed > 0 and all(v in final_text for v in TOOLS_EXPECTED)
    return data


XML_FUNCTION_RE = re.compile(r"<function\s+name=\"([^\"]+)\">(.*?)</function>", re.S)
XML_PARAM_RE = re.compile(r"<param\s+name=\"([^\"]+)\">(.*?)</param>", re.S)
XML_FUNCTION_B_RE = re.compile(r"<function=([A-Za-z0-9_.\-]+)>(.*?)</function>", re.S)
XML_PARAMETER_B_RE = re.compile(r"<parameter=([A-Za-z0-9_.\-]+)>\s*(.*?)\s*</parameter>", re.S)


def parse_content_tool_calls(text: str) -> list[dict[str, Any]]:
    """Fallback: tool call scritti nel corpo della risposta (formati MiniCPM)."""
    calls: list[dict[str, Any]] = []
    for i, (name, body) in enumerate(XML_FUNCTION_RE.findall(text or "")):
        args = {k: v.strip() for k, v in XML_PARAM_RE.findall(body)}
        calls.append({"id": f"call_xml_{i}", "type": "function", "function": {"name": name, "arguments": args}})
    for i, (name, body) in enumerate(XML_FUNCTION_B_RE.findall(text or "")):
        args = {k: v.strip() for k, v in XML_PARAMETER_B_RE.findall(body)}
        calls.append({"id": f"call_xmlb_{i}", "type": "function", "function": {"name": name, "arguments": args}})
    return calls


# --- Gestione llama-swap

def running_models(client: httpx.Client, base_url: str) -> list[str]:
    try:
        r = client.get(f"{base_url.rstrip('/')}/running", timeout=15)
        data = r.json()
        return list(data.get("running") or [])
    except (httpx.HTTPError, ValueError) as exc:
        print(f"  ! /running fallito: {exc}", file=sys.stderr)
        return []


def unload_all(client: httpx.Client, base_url: str) -> dict[str, Any]:
    t0 = time.monotonic()
    info: dict[str, Any] = {"before": running_models(client, base_url)}
    try:
        r = client.post(f"{base_url.rstrip('/')}/api/models/unload", timeout=60)
        info["status_code"] = r.status_code
    except httpx.HTTPError as exc:
        info["error"] = str(exc)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if not running_models(client, base_url):
            break
        time.sleep(1.0)
    info["after"] = running_models(client, base_url)
    info["unload_ms"] = int((time.monotonic() - t0) * 1000)
    return info


def wait_empty(client: httpx.Client, base_url: str, seconds: int = 30) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and running_models(client, base_url):
        time.sleep(1.0)


def list_profiles(client: httpx.Client, base_url: str) -> dict[str, dict[str, Any]]:
    r = client.get(f"{base_url.rstrip('/')}/v1/models", timeout=20)
    r.raise_for_status()
    out: dict[str, dict[str, Any]] = {}
    for item in r.json().get("data") or []:
        out[item["id"]] = {
            "status": (item.get("status") or {}).get("value"),
            "description": item.get("description"),
            "function_calling": bool((item.get("capabilities") or {}).get("function_calling")),
        }
    return out


def warmup(client: httpx.Client, base_url: str, model_id: str) -> dict[str, Any]:
    """Prima richiesta sul modello: llama-swap scarica l'eventuale modello residente e lo carica."""
    t0 = time.monotonic()
    res = chat_stream(
        client,
        base_url,
        model_id,
        [{"role": "user", "content": "ping"}],
        max_tokens=8,
        timeout_s=600,
    )
    return {
        "warmup_total_ms": int((time.monotonic() - t0) * 1000),
        "warmup_ttft_ms": None if res.ttft_s is None else int(res.ttft_s * 1000),
        "model_served": res.model_served,
        "error": res.error,
    }


# --- Report

def summarize_model(model_id: str, results: dict[str, Any]) -> dict[str, Any]:
    def collect(section: str, key: str) -> list[float]:
        values = []
        for item in results.get(section, []):
            v = item.get(key)
            if isinstance(v, (int, float)):
                values.append(float(v))
        return values

    def collect_rounds(key: str) -> list[float]:
        """Include anche le richieste della prova di tool calling (una per round)."""
        values = []
        for trial in results.get("tool_calling", []):
            for rnd in trial.get("rounds", []):
                v = (rnd.get("request") or {}).get(key)
                if isinstance(v, (int, float)):
                    values.append(float(v))
        return values

    def stats(key: str) -> dict[str, Any]:
        values = collect("reasoning", key) + collect("coding", key) + collect_rounds(key)
        if not values:
            return {"n": 0}
        return {
            "n": len(values),
            "min": round(min(values), 3),
            "avg": round(statistics.mean(values), 3),
            "max": round(max(values), 3),
            "stdev": round(statistics.pstdev(values), 3) if len(values) > 1 else 0.0,
        }

    gen = collect("reasoning", "server_gen_tok_s") + collect("coding", "server_gen_tok_s")
    errors = [
        item["error"]
        for section in ("reasoning", "coding", "tool_calling")
        for item in results.get(section, [])
        if section != "tool_calling" and item.get("error")
    ]
    errors += [
        r["request"]["error"]
        for r in results.get("tool_calling", [])
        if r.get("request", {}).get("error")
    ]
    total_requests = len(results.get("reasoning", [])) + len(results.get("coding", []))
    total_requests += sum(len(r.get("rounds", [])) for r in results.get("tool_calling", []))

    return {
        "elapsed_s": results.get("elapsed_s"),
        "model_id": model_id,
        "model_served": results.get("model_served"),
        "swap_ms": results.get("warmup", {}).get("warmup_ttft_ms"),
        "swap_total_ms": results.get("warmup", {}).get("warmup_total_ms"),
        "ttft_s": stats("ttft_s"),
        "gen_tok_s_server": {
            "n": len(gen),
            "min": round(min(gen), 2) if gen else None,
            "avg": round(statistics.mean(gen), 2) if gen else None,
            "max": round(max(gen), 2) if gen else None,
        },
        "gen_tok_s_client": stats("client_tok_s"),
        "prompt_tok_s_server": stats("server_prompt_tok_s"),
        "reasoning_accuracy": {
            "trials": len(results.get("reasoning", [])),
            "hits": sum(1 for r in results.get("reasoning", []) if r.get("expected_value_found")),
        },
        "reasoning_empty_content": sum(1 for r in results.get("reasoning", []) if r.get("content_chars", 0) == 0),
        "coding": {
            "trials": len(results.get("coding", [])),
            "syntax_ok": sum(1 for r in results.get("coding", []) if r.get("syntax_ok")),
            "required_function": sum(1 for r in results.get("coding", []) if r.get("has_required_function")),
        },
        "tool_calling": {
            "trials": len(results.get("tool_calling", [])),
            "calls_emitted": sum(r.get("tool_calls_emitted", 0) for r in results.get("tool_calling", [])),
            "calls_executed": sum(r.get("tool_calls_executed", 0) for r in results.get("tool_calling", [])),
            "roundtrip_verified": sum(1 for r in results.get("tool_calling", []) if r.get("roundtrip_verified")),
            "call_source": sorted({r.get("call_source") for r in results.get("tool_calling", [])}),
        },
        "stability": {
            "requests": total_requests,
            "errors": len(errors),
            "error_details": errors[:6],
        },
        "resources": results.get("resources_battery", {}),
        "resources_full_phase": results.get("resources", {}),
    }


def build_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# KOVARA - BENCHMARK esperti (master plan §21)",
        "",
        f"Data run: {report['started_at']}",
        f"Script: `{report['script']}` (riproducibile: prompt fissi, {report['trials']} prove per test)",
        f"Endpoint: `{report['base_url']}` (llama-swap, swap automatico)",
        f"Jetson: `{report['ssh_target']}` (campionamento RAM/RSS/CPU/temperatura/assorbimento, sola lettura)",
        f"Build llama-server: `{report['system_fingerprint']}`",
        "",
        "## Configurazione del benchmark",
        "",
        f"- Modelli confrontati: {', '.join(report['models'])}",
        "- Test: ragionamento aritmetico (1,95 GiB attesi), coding (`ast.parse`, nessuna esecuzione del codice generato), tool calling con strumenti realmente eseguiti e round-trip verificato.",
        "- Prima di ogni modello: `POST /api/models/unload` per partire con RAM libera (`llama-embed.service` mai coinvolto).",
        "- `swap_ms` = tempo del primo token della richiesta di warm-up: include scarico del modello residente, avvio di llama-server e caricamento in RAM.",
        "",
        "## Risultati comparativi",
        "",
        "| Modello | swap (s) | TTFT (s) | tok/s server | tok/s client | tok/s prompt | RAM lib. min (MB) | RSS max (MB) | Assorb. max (W) | Temp max (°C) | Coding ok | Tool calls (emesse/eseguite) | Round-trip | Errori |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for m in report["models_results"]:
        tool = m["tool_calling"]
        lines.append(
            "| {id} | {swap} | {ttft} | {gen} | {client} | {prompt} | {ram} | {rss} | {pw} | {t} | {code} | {calls} | {rt} | {err} |".format(
                id=m["model_id"],
                swap="-" if m["swap_ms"] is None else round(m["swap_ms"] / 1000, 1),
                ttft="-" if not m["ttft_s"].get("avg") else f"{m['ttft_s']['avg']:.2f}",
                gen="-" if m["gen_tok_s_server"].get("avg") is None else f"{m['gen_tok_s_server']['avg']:.1f}",
                client="-" if not m["gen_tok_s_client"].get("avg") else f"{m['gen_tok_s_client']['avg']:.1f}",
                prompt="-" if not m["prompt_tok_s_server"].get("avg") else f"{m['prompt_tok_s_server']['avg']:.1f}",
                ram=m["resources"].get("mem_available_min_mb", "-"),
                rss=m["resources"].get("llama_rss_max_mb", "-"),
                pw=m["resources"].get("power_w_max", "-"),
                t=m["resources"].get("temp_max_c", "-"),
                code=f"{m['coding']['syntax_ok']}/{m['coding']['trials']}",
                calls=f"{tool['calls_emitted']}/{tool['calls_executed']}",
                rt=f"{tool['roundtrip_verified']}/{tool['trials']}",
                err=m["stability"]["errors"],
            )
        )
    lines += [
        "",
        "## Modelli realmente serviti (verifica anti-fantasma)",
        "",
        "L'id richiesto e il percorso del modello caricato nel server, misurati sulla prima risposta di ogni modello:",
        "",
        "| id richiesto | modello servito da llama-server |",
        "|---|---|",
    ]
    for m in report["models_results"]:
        lines.append(f"| `{m['model_id']}` | `{m['model_served']}` |")
    lines += [
        "",
        "## Accuratezza del ragionamento",
        "",
        "| Modello | Prove | Valore atteso trovato (1,95) | Risposte senza `content` |",
        "|---|---|---|---|",
    ]
    for m in report["models_results"]:
        acc = m["reasoning_accuracy"]
        lines.append(
            f"| {m['model_id']} | {acc['trials']} | {acc['hits']}/{acc['trials']} | {m['reasoning_empty_content']} |"
        )
    lines += [
        "",
        "## Note di lettura",
        "",
        "- `tok/s server` viene dal campo `timings` di llama-server (solo generazione, senza HTTP); `tok/s client` include streaming e overhead HTTP.",
        "- RSS e RAM sono misurati dall'esterno: l'RSS include anche il servizio embeddings sempre residente (~480 MB).",
        "- I risultati non contengono una decisione: la scelta del modello General spetta all'operatore.",
        "- `RAM lib. min` e `RSS max` si riferiscono alla batteria di test con il modello carico; l'RSS include anche il servizio embeddings residente.",
        "- La finestra completa (unload + caricamento + test) e' nel file JSON in `resources_full_phase`.",
        "- Assorbimento misurato dal sensore ina3221 (VDD_IN) sulla Jetson, senza sudo.",
        "",
    ]
    return "\n".join(lines)


# --- Esecuzione

def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark esperti KOVARA (§21)")
    parser.add_argument("--base-url", default=SWAP_BASE)
    parser.add_argument("--ssh-target", default=SSH_TARGET)
    parser.add_argument("--models", default=",".join(BASE_MODELS))
    parser.add_argument("--include-alternatives", action="store_true")
    parser.add_argument("--only", default=None, help="Un solo modello id (override di --models)")
    parser.add_argument("--trials", type=int, default=2)
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--skip-ssh", action="store_true")
    parser.add_argument("--no-teardown", action="store_true")
    parser.add_argument("--out-dir", default=str(ROOT / "data" / "benchmarks"))
    parser.add_argument("--write-doc", default=None, help="Percorso markdown da generare con i numeri misurati")
    args = parser.parse_args()

    models = [args.only] if args.only else [m.strip() for m in args.models.split(",") if m.strip()]
    if args.include_alternatives:
        models += [m for m in ALTERNATIVE_MODELS if m not in models]

    client = httpx.Client()
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    print(f"Benchmark KOVARA - {started_at}")
    print(f"Endpoint: {args.base_url} - modelli: {', '.join(models)}")

    profiles = list_profiles(client, args.base_url)
    missing = [m for m in models if m not in profiles]
    if missing:
        print(f"MODELLI NON PRESENTI IN llama-swap: {missing}", file=sys.stderr)
        return 2

    embed_before = "non verificato"
    if not args.skip_ssh:
        embed_before = ssh_run(args.ssh_target, "systemctl is-active llama-embed.service")
        print(f"llama-embed.service prima del run: {embed_before}")

    wait_empty(client, args.base_url)
    baseline = running_models(client, args.base_url)
    print(f"Modelli caricati prima del run: {baseline or 'nessuno'}")
    time.sleep(2.0)

    sampler = JetsonSampler(args.ssh_target)
    if not args.skip_ssh:
        sampler.start()
        time.sleep(2.5)

    # scarto di clock fra coordinatore e Jetson (perche' i timestamp SSH non sono comparabili col locale)
    clock_skew: float | None = None
    if not args.skip_ssh:
        remote_ts = ssh_run(args.ssh_target, "date +%s")
        try:
            clock_skew = round(float(remote_ts) - time.time(), 2)
        except ValueError:
            clock_skew = None
        print(f"scarto clock Jetson - coordinatore: {clock_skew} s")

    fingerprint = None
    models_results: list[dict[str, Any]] = []
    full_results: dict[str, Any] = {}

    try:
        for model_id in models:
            print(f"\n=== {model_id} ===")
            mark_phase = sampler.mark() if not args.skip_ssh else 0
            unload_info = unload_all(client, args.base_url)
            print(f"  preload/unload: prima={unload_info['before']} dopo={unload_info['after']} ({unload_info['unload_ms']} ms)")
            warm = warmup(client, args.base_url, model_id)
            print(f"  warm-up: {warm['warmup_total_ms']} ms (primo token {warm['warmup_ttft_ms']} ms) - servito: {warm['model_served']}")

            t_start = time.time()
            mark_start = sampler.mark() if not args.skip_ssh else 0
            results: dict[str, Any] = {"warmup": warm, "model_served": warm["model_served"], "reasoning": [], "coding": [], "tool_calling": []}
            for trial in range(args.trials):
                r1 = test_reasoning(client, args.base_url, model_id, args.max_tokens)
                results["reasoning"].append(r1)
                print(
                    f"  [ragionamento {trial + 1}] TTFT {r1['ttft_s']} s - out {r1['completion_tokens']} tok "
                    f"- server {r1['server_gen_tok_s']} tok/s - atteso trovato: {r1['expected_value_found']}"
                )
            for trial in range(args.trials):
                r2 = test_coding(client, args.base_url, model_id, args.max_tokens)
                results["coding"].append(r2)
                print(
                    f"  [coding {trial + 1}] sintassi {r2['syntax_ok']} - funzione richiesta {r2['has_required_function']} "
                    f"- {r2['completion_tokens']} tok"
                )
            for trial in range(args.trials):
                r3 = test_tool_calling(client, args.base_url, model_id, args.max_tokens)
                results["tool_calling"].append(r3)
                print(
                    f"  [tool calling {trial + 1}] sorgente {r3['call_source']} - emesse {r3['tool_calls_emitted']} "
                    f"- eseguite {r3['tool_calls_executed']} - round-trip verificato {r3['roundtrip_verified']}"
                )
            t_end = time.time()
            mark_end = sampler.mark() if not args.skip_ssh else 0
            results["wall_s"] = round(t_end - t_start, 1)

            fingerprint = fingerprint or next(
                (
                    r.get("system_fingerprint")
                    for section in ("reasoning", "coding", "tool_calling")
                    for r in results[section]
                    if r.get("system_fingerprint")
                ),
                None,
            )

            if args.skip_ssh:
                results["resources"] = {"samples": 0}
                results["resources_battery"] = {"samples": 0}
            else:
                window = sampler.window(mark_phase, mark_end)
                window["includes"] = "fase completa: unload del modello precedente + caricamento + batteria"
                battery = sampler.window(mark_start, mark_end)
                battery["includes"] = "sola batteria di test: modello gia' caricato e residente"
                window["resident_rss_baseline_mb"] = round(sampler.samples[0]["llama_rss_kb"] / 1024, 1) if sampler.samples else None
                battery["resident_rss_baseline_mb"] = window["resident_rss_baseline_mb"]
                results["resources"] = window
                results["resources_battery"] = battery
            print(f"  risorse (modello residente): {results['resources_battery']}")
            results["elapsed_s"] = round(t_end - t_start, 1)

            full_results[model_id] = results
            models_results.append(summarize_model(model_id, results))
    finally:
        if not args.skip_ssh:
            sampler.stop()
            if sampler.samples:
                print(
                    f"  campionamento ok: {len(sampler.samples)} campioni, primo: {sampler.raw_first_line}"
                )
            if sampler.error:
                print(f"  ! campionamento SSH: {sampler.error}", file=sys.stderr)
            if sampler.stderr_tail:
                print(f"  ! stderr ssh: {sampler.stderr_tail}", file=sys.stderr)
        if not args.no_teardown:
            info = unload_all(client, args.base_url)
            print(f"\nTeardown: models caricati dopo unload = {info['after'] or 'nessuno'}")
        if not args.skip_ssh:
            embed_after = ssh_run(args.ssh_target, "systemctl is-active llama-embed.service")
            print(f"llama-embed.service dopo il run: {embed_after}")
            mem = ssh_run(args.ssh_target, "awk '/MemAvailable/{print $2}' /proc/meminfo")
            print(f"RAM libera dopo teardown (kB): {mem}")

    samples = sampler.samples
    report: dict[str, Any] = {
        "started_at": started_at,
        "script": "scripts/benchmark_experts.py",
        "base_url": args.base_url,
        "ssh_target": args.ssh_target,
        "models": models,
        "trials": args.trials,
        "max_tokens": args.max_tokens,
        "temperature": args.temperature,
        "system_fingerprint": fingerprint,
        "llama_embed_before": embed_before,
        "llama_embed_after": "non verificato" if args.skip_ssh else ssh_run(args.ssh_target, "systemctl is-active llama-embed.service"),
        "prompts": {
            "reasoning": PROMPT_REASONING,
            "coding": PROMPT_CODING,
            "tools": PROMPT_TOOLS,
        },
        "resources_baseline": {
            "llama_samples": len(samples),
            "sampler_error": sampler.error if not args.skip_ssh else "campionamento disabilitato",
            "sampler_stderr": sampler.stderr_tail if not args.skip_ssh else None,
            "sampler_first_sample": sampler.raw_first_line if not args.skip_ssh else None,
            "clock_skew_s": clock_skew,
            "idle_mem_available_mb": round(min(s["mem_available_kb"] for s in samples) / 1024, 1) if samples else None,
            "idle_power_w_max": round(max(s["power_w"] for s in samples), 2) if samples else None,
            "idle_temp_max_c": round(max(s["temp_max_mc"] for s in samples) / 1000, 1) if samples else None,
        },
        "models_results": models_results,
        "raw": full_results,
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = started_at.replace(":", "").replace("+0000", "Z")
    json_path = out_dir / f"benchmark-{stamp}.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nRisultati completi salvati in: {json_path}")

    md = build_markdown(report)
    if args.write_doc:
        doc_path = Path(args.write_doc)
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(md, encoding="utf-8")
        print(f"Report markdown scritto in: {doc_path}")
    print("\n" + md)

    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
