#!/usr/bin/env python3
"""Shim FLUX.2 per KOVARA: API stile sd-server, un processo sd-cli nuovo per task.

Perche' esiste: sulla Jetson (Orin, 7.6 GB) sd-server con FLUX.2 klein 4B tiene 4,1-5,3 GB
residenti dopo una generazione e la chiamata successiva fallisce con
"RAM graph capacity exceeded" (misurato 2026-11-28: 1a OK, 2a OK, 3a fallita). Lanciare
sd-cli come processo nuovo per ogni task libera tutta la memoria tra un task e l'altro.

Cio' che dichiara (nessun comportamento nascosto):
- prima di generare scarica gli agenti llama-swap (figli di llama-swap, stesso utente);
  llama-embed NON viene toccato;
- se MemAvailable e' sotto MEM_MIN_MB rifiuta con HTTP 503 e motivo nel corpo;
- batch_size > 1 viene reso come N esecuzioni SEQUENZIALI di sd-cli (non batch interno),
  perche' il picco di memoria non regge un batch;
- il modello dichiarato in /v1/models e' MODEL_ID, perche' e' il modello realmente caricato
  da sd-cli a ogni chiamata.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIN = "/home/jetson/ai/stable-diffusion.cpp/build-cuda-min/bin/sd-cli"
DIFFUSION = "/home/jetson/ai/models/diffusion_models/flux-2-klein-4b-Q4_0.gguf"
VAE = "/home/jetson/ai/models/vae/flux2-vae-bfl.safetensors"
LLM = "/home/jetson/ai/models/text_encoders/Qwen3-4B-Q2_K.gguf"

MODEL_ID = "sd-cpp-local"
PORT = 8084
OUT_DIR = "/home/jetson/ai/models/out"
LOG_PATH = "/home/jetson/ai/flux_shim.log"

# Misurato: generazione riuscita con MemAvailable 4420-4783 MB; sotto ~2 GB fallita.
MEM_MIN_MB = 4000
GEN_TIMEOUT_S = 840
MAX_IMAGES = 4
LOCK = threading.Lock()


def log(msg: str) -> None:
    line = "%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    sys.stderr.write(line)
    sys.stderr.flush()
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def mem_available_mb() -> int:
    with open("/proc/meminfo", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                return int(re.sub(r"[^0-9]", "", line)) // 1024
    return -1


def _ppid(pid: int) -> int:
    with open("/proc/%d/stat" % pid, "rb") as fh:
        data = fh.read().decode("utf-8", errors="replace")
    # oltre il campo comm (che puo' contenere spazi) restano i campi successivi: ppid e' il 4o
    tail = data.rsplit(")", 1)[-1].split()
    return int(tail[1])


def unload_llm_agents() -> tuple[list[int], str]:
    """Termina (SIGTERM) i llama-server generati da llama-swap.

    Non tocca llama-embed: quello e' avviato da systemd (ppid 1), non da llama-swap.
    Ritorna (pid_terminati, nota).
    """
    swap_pids = set()
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % entry, encoding="utf-8") as fh:
                if fh.read().strip() == "llama-swap":
                    swap_pids.add(int(entry))
        except OSError:
            continue
    killed: list[int] = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            with open("/proc/%s/comm" % entry, encoding="utf-8") as fh:
                comm = fh.read().strip()
            if comm != "llama-server":
                continue
            if _ppid(pid) not in swap_pids:
                continue
            os.kill(pid, signal.SIGTERM)
            killed.append(pid)
        except (OSError, IndexError, ValueError):
            continue
    if killed:
        time.sleep(4)
        return killed, "scaricati agenti llama-swap %s" % killed
    return killed, "nessun agente llama-swap residente"


def build_command(body: dict, out_path: str) -> list[str]:
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("prompt vuoto")
    cmd = [
        BIN,
        "--diffusion-model", DIFFUSION,
        "--vae", VAE,
        "--llm", LLM,
        "--mmap",
        "--vae-tiling",
        "--backend", "te=cpu",
        "-p", prompt,
        "-H", str(int(body.get("height") or 512)),
        "-W", str(int(body.get("width") or 512)),
        "--steps", str(int(body.get("steps") or 4)),
        "--cfg-scale", str(float(body.get("cfg_scale") if body.get("cfg_scale") is not None else 1.0)),
        "-o", out_path,
    ]
    negative = body.get("negative_prompt")
    if negative:
        cmd += ["-n", str(negative)]
    if body.get("seed") is not None:
        cmd += ["--seed", str(int(body["seed"]))]
    return cmd


def run_one(cmd: list[str], out_path: str) -> dict:
    started = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd="/home/jetson/ai",
        capture_output=True,
        text=True,
        timeout=GEN_TIMEOUT_S,
    )
    elapsed = int(time.monotonic() - started)
    if proc.returncode != 0 or not os.path.exists(out_path):
        tail = (proc.stdout or "") + "\n" + (proc.stderr or "")
        raise RuntimeError("sd-cli exit=%s in %s s: %s" % (proc.returncode, elapsed, tail[-400:]))
    data = open(out_path, "rb").read()
    sha = hashlib.sha256(data).hexdigest()
    os.remove(out_path)
    return {
        "b64": base64.b64encode(data).decode("ascii"),
        "bytes": len(data),
        "sha256": sha,
        "elapsed_s": elapsed,
    }


def generate(body: dict) -> tuple[dict, int]:
    try:
        count = int(body.get("batch_size") or 1)
    except (TypeError, ValueError):
        count = 1
    count = max(1, min(count, MAX_IMAGES))

    before = mem_available_mb()
    note = "MemAvailable=%s MB" % before
    if before < MEM_MIN_MB:
        killed, note2 = unload_llm_agents()
        after = mem_available_mb()
        note = "%s; %s; MemAvailable dopo=%s MB" % (note, note2, after)
        if after < MEM_MIN_MB:
            return (
                {
                    "error": "RAM insufficiente per FLUX.2: %s (minimo %s MB). Nessun modello caricato."
                    % (note, MEM_MIN_MB),
                    "mem_available_mb": after,
                },
                503,
            )

    images: list[dict] = []
    notes: list[str] = []
    try:
        for index in range(count):
            out_path = os.path.join(OUT_DIR, "shim_%d_%d.png" % (int(time.time()), index))
            single = dict(body)
            single["batch_size"] = 1
            if count > 1 and body.get("seed") is not None:
                single["seed"] = int(body["seed"]) + index
            images.append(run_one(build_command(single, out_path), out_path))
        if count > 1:
            notes.append("batch_size=%d reso come %d esecuzioni sequenziali di sd-cli" % (count, count))
    except subprocess.TimeoutExpired:
        return ({"error": "sd-cli superato %s s; processo terminato" % GEN_TIMEOUT_S}, 504)
    except Exception as exc:  # motivo dichiarato, niente crash silenzioso
        return ({"error": "generazione fallita: %s" % exc}, 500)

    payload = {
        "images": [item["b64"] for item in images],
        "parameters": {
            "steps": int(body.get("steps") or 4),
            "cfg_scale": float(body.get("cfg_scale") if body.get("cfg_scale") is not None else 1.0),
            "width": int(body.get("width") or 512),
            "height": int(body.get("height") or 512),
            "seed": body.get("seed"),
            "batch_size": count,
        },
        "model": MODEL_ID,
        "info": "flux2-klein-4b-Q4_0 via sd-cli one-shot | %s | %s | esiti: %s" % (
            note,
            "; ".join(notes) if notes else "1 esecuzione",
            ", ".join("%s byte sha256 %s in %s s" % (i["bytes"], i["sha256"][:12], i["elapsed_s"]) for i in images),
        ),
    }
    log("OK %s" % payload["info"])
    return payload, 200


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802 (firma http.server)
        if self.path.startswith("/v1/models"):
            self._send(200, {"data": [{"id": MODEL_ID, "object": "model", "owned_by": "local"}]})
            return
        if self.path.startswith("/sdcpp/v1/models/status"):
            self._send(200, {"status": "ok", "model": MODEL_ID, "mode": "one-shot sd-cli"})
            return
        if self.path.startswith("/health"):
            self._send(200, {"ok": True, "model": MODEL_ID, "mem_available_mb": mem_available_mb()})
            return
        self._send(404, {"error": "endpoint non supportato dallo shim: %s" % self.path})

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.startswith("/sdapi/v1/txt2img"):
            self._send(404, {"error": "endpoint non supportato dallo shim: %s" % self.path})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception as exc:
            self._send(400, {"error": "corpo JSON non valido: %s" % exc})
            return
        if not LOCK.acquire(blocking=False):
            self._send(429, {"error": "shim gia' occupato in una generazione: riprova"})
            return
        try:
            payload, code = generate(body)
        finally:
            LOCK.release()
        self._send(code, payload)

    def log_message(self, fmt: str, *args) -> None:  # niente stdout di http.server
        log("http %s" % (fmt % args))


def main() -> int:
    for path in (BIN, DIFFUSION, VAE, LLM):
        if not os.path.exists(path):
            log("ERRORE: file mancante %s" % path)
            return 1
    os.makedirs(OUT_DIR, exist_ok=True)
    log("shim FLUX in ascolto su 0.0.0.0:%d (one-shot sd-cli, MEM_MIN_MB=%d)" % (PORT, MEM_MIN_MB))
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
