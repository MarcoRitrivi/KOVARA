#!/usr/bin/env python3
"""Verifica reale di Vision e OCR sulla Jetson con un llama-server temporaneo.

Perche' temporaneo: i profili permanenti vanno in config/jetson/swap.yaml, ma il
riavvio di llama-swap.service richiede sudo sulla Jetson (non disponibile al
coordinatore). Qui viene avviato un llama-server su porta dedicata (default 8099)
dall'utente jetson, si invia una vera immagine, si controlla la risposta e il
processo viene terminato.

Regole:
- llama-embed.service (8081) mai toccato; llama-swap (8080) solo letto/unload
- nessuna scrittura fuori da /tmp sulla Jetson
- nessun servizio systemd avviato o fermato

Uso:
    .venv/bin/python scripts/jetson_verify_vision_ocr.py --which vision
    .venv/bin/python scripts/jetson_verify_vision_ocr.py --which both
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

SSH_TARGET = "jetson@192.168.1.24"
LLAMA_SERVER = "/home/jetson/ai/llama.cpp/build/bin/llama-server"
MODELS_BASE = "/home/jetson/ai/models"

PROFILES = {
    "vision": {
        "model": f"{MODELS_BASE}/minicpm-v-4.7-1b/MiniCPM-V-4_7-1B-Q4_K_M.gguf",
        "mmproj": f"{MODELS_BASE}/minicpm-v-4.7-1b/mmproj-model-f16-4x.gguf",
        "ctx": 8192,
        "image": ROOT / "data" / "testimg" / "forme.png",
        "prompt": (
            "Descrivi l'immagine in una frase: quali forme sono presenti, di che colore, "
            "e in quale zona dell'immagine si trovano. Rispondi in italiano."
        ),
        # parole attese (minori): devono comparire nella risposta
        "expected": [["rosso", "red"], ["cerchio", "circle"], ["blu", "blue"], ["quadrat", "square"]],
    },
    "ocr": {
        "model": f"{MODELS_BASE}/minicpm-ocr-1.0/MiniCPM-OCR-1_0-Q4_K_M.gguf",
        "mmproj": f"{MODELS_BASE}/minicpm-ocr-1.0/mmproj-model-f16-4x.gguf",
        "ctx": 8192,
        "image": ROOT / "data" / "testimg" / "testo.png",
        "prompt": "Trascrivi esattamente il testo visibile nell'immagine, senza commenti.",
        "expected": [["kovara"], ["42"]],
    },
}


def ssh(command: str, input_text: str | None = None, timeout: int = 300) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=10", SSH_TARGET, command],
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def mem_available_mb() -> float | None:
    code, out, _ = ssh("awk '/MemAvailable/{print $2}' /proc/meminfo")
    try:
        return round(int(out.strip()) / 1024, 1)
    except ValueError:
        return None


def embed_active() -> str:
    _, out, _ = ssh("systemctl is-active llama-embed.service")
    return out.strip() or "sconosciuto"


def swap_running() -> list[str]:
    _, out, _ = ssh("curl -s -m 10 http://127.0.0.1:8080/running")
    try:
        return [m.get("model", "?") for m in json.loads(out).get("running", [])]
    except json.JSONDecodeError:
        return []


def start_server(profile: dict[str, Any], port: int, image_max_tokens: int | None = None) -> tuple[str | None, str]:
    """Avvia llama-server in background sulla Jetson. Restituisce (pid, log_path)."""
    log_path = f"/tmp/kovara_verify_{port}.log"
    # MiniCPM-V usa risoluzione dinamica: senza limite il server sotto-campiona
    # l'immagine (misurato: 304 prompt token per 320x240 con la default).
    image_flags = f"  --image-max-tokens {image_max_tokens} \\\n" if image_max_tokens else ""
    script = f"""
mkdir -p /tmp
nohup {LLAMA_SERVER} \\
  --host 127.0.0.1 \\
  --port {port} \\
  --model {profile['model']} \\
  --mmproj {profile['mmproj']} \\
{image_flags}  --n-gpu-layers 99 \\
  --ctx-size {profile['ctx']} \\
  --batch-size 512 \\
  --ubatch-size 128 \\
  --threads 6 \\
  --threads-batch 6 \\
  --flash-attn on \\
  --jinja \\
  --temp 0.2 \\
  --timeout 600 \\
  > {log_path} 2>&1 < /dev/null &
echo $!
"""
    code, out, err = ssh("bash -s", input_text=script, timeout=60)
    pid = out.strip().splitlines()[-1] if out.strip() else None
    if code != 0 or not pid or not pid.isdigit():
        return None, f"avvio fallito rc={code}: {err or out}"
    return pid, log_path


def wait_health(port: int, seconds: int) -> tuple[bool, str]:
    deadline = time.time() + seconds
    while time.time() < deadline:
        code, out, _ = ssh(f"curl -s -m 5 -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{port}/health")
        if out.strip() == "200":
            return True, "health 200"
        time.sleep(3)
    _, log_tail, _ = ssh(f"tail -25 /tmp/kovara_verify_{port}.log")
    return False, f"health non raggiunta in {seconds} s. Log server:\n{log_tail}"


def stop_server(pid: str, port: int) -> None:
    ssh(f"kill {pid} 2>/dev/null; sleep 2; kill -9 {pid} 2>/dev/null; true", timeout=30)


def ask_server(profile: dict[str, Any], port: int, prompt: str | None = None) -> dict[str, Any]:
    image_b64 = base64.b64encode(profile["image"].read_bytes()).decode("ascii")
    prompt = prompt or profile["prompt"]
    payload = {
        "model": "kovara-verify",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
                ],
            }
        ],
        "max_tokens": 220,
        "temperature": 0.2,
    }
    req_path = f"/tmp/kovara_req_{port}.json"
    ssh(f"cat > {req_path}", input_text=json.dumps(payload), timeout=120)
    t0 = time.monotonic()
    code, out, err = ssh(
        f"curl -s -m 300 -X POST http://127.0.0.1:{port}/v1/chat/completions "
        f"-H 'Content-Type: application/json' -d @{req_path}",
        timeout=330,
    )
    elapsed = round(time.monotonic() - t0, 2)
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return {"ok": False, "elapsed_s": elapsed, "error": f"risposta non JSON (rc={code}): {out[:400] or err[:400]}"}
    if "error" in data:
        return {"ok": False, "elapsed_s": elapsed, "error": json.dumps(data["error"])[:400]}
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content") or message.get("reasoning_content") or ""
    usage = data.get("usage") or {}
    return {
        "ok": True,
        "elapsed_s": elapsed,
        "finish_reason": choice.get("finish_reason"),
        "content": content,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "timings": data.get("timings", {}),
    }


def check_expected(text: str, expected: list[list[str]]) -> dict[str, Any]:
    lowered = (text or "").lower()
    hits = {"/".join(group): any(word in lowered for word in group) for group in expected}
    return {"groups": hits, "all_found": all(hits.values()), "score": f"{sum(hits.values())}/{len(hits)}"}


def run(which: str, port: int, load_timeout: int, image_max_tokens: int | None = None,
        prompt_override: str | None = None) -> int:
    profile = PROFILES[which]
    print(f"\n=== verifica {which} ===")
    print(f"modello: {profile['model']}")
    print(f"mmproj : {profile['mmproj']}")
    print(f"immagine test: {profile['image']}")
    if image_max_tokens:
        print(f"image-max-tokens: {image_max_tokens}")

    missing_local: list[str] = []
    for path in (profile["model"], profile["mmproj"]):
        if ssh(f"test -e {path}")[0] != 0:
            print(f"FILE ASSENTE sulla Jetson: {path}", file=sys.stderr)
            return 2
    if not profile["image"].exists():
        print(f"immagine di test assente: {profile['image']} (esegui scripts/make_test_images.py)", file=sys.stderr)
        return 2

    before_mem = mem_available_mb()
    print(f"RAM libera prima: {before_mem} MB - llama-swap /running: {swap_running() or 'nessuno'}")

    pid, info = start_server(profile, port, image_max_tokens)
    if not pid:
        print(f"ERRORE avvio llama-server: {info}", file=sys.stderr)
        return 1
    print(f"llama-server temporaneo avviato (pid {pid}, porta {port})")

    try:
        ok, reason = wait_health(port, load_timeout)
        if not ok:
            print(f"ERRORE caricamento modello: {reason}", file=sys.stderr)
            return 1
        print(f"modello caricato: {reason}")
        during_mem = mem_available_mb()
        print(f"RAM libera col modello carico: {during_mem} MB")

        result = ask_server(profile, port, prompt_override)
        if not result["ok"]:
            print(f"ERRORE richiesta multimodale: {result['error']}", file=sys.stderr)
            _, log_tail, _ = ssh(f"tail -20 /tmp/kovara_verify_{port}.log")
            print(log_tail, file=sys.stderr)
            return 1
        verdict = check_expected(result["content"], profile["expected"])
        print(f"risposta in {result['elapsed_s']} s - finish={result['finish_reason']} "
              f"- prompt token {result['prompt_tokens']} - output token {result['completion_tokens']}")
        print(f"contenuto: {result['content'][:600]}")
        print(f"verifica attese: {verdict['score']} -> {verdict['groups']}")
        report = {
            "which": which,
            "model": profile["model"],
            "mmproj": profile["mmproj"],
            "image_max_tokens": image_max_tokens,
            "prompt_usato": prompt_override or profile["prompt"],
            "ram_libera_prima_mb": before_mem,
            "ram_libera_col_modello_mb": during_mem,
            "richiesta": result,
            "verdetto": verdict,
        }
        out_file = ROOT / "data" / f"verifica_{which}_{int(time.time())}.json"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"report: {out_file}")
        return 0 if verdict["all_found"] else 3
    finally:
        if pid:
            stop_server(pid, port)
        ssh(f"rm -f /tmp/kovara_req_{port}.json", timeout=30)
        after_mem = mem_available_mb()
        print(f"llama-server terminato. RAM libera dopo: {after_mem} MB")
        print(f"llama-swap /running: {swap_running() or 'nessuno'}")
        print(f"llama-embed.service: {embed_active()}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica Vision/OCR con llama-server temporaneo sulla Jetson")
    parser.add_argument("--which", choices=["vision", "ocr", "both"], default="both")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--load-timeout", type=int, default=300, help="secondi massimi per il caricamento")
    parser.add_argument("--image-max-tokens", type=int, default=None,
                        help="risoluzione immagine richiesta al server (MiniCPM-V: default del server troppo bassa)")
    parser.add_argument("--prompt", default=None, help="prompt sostitutivo per entrambe le verifiche")
    args = parser.parse_args()

    targets = ["vision", "ocr"] if args.which == "both" else [args.which]
    rc = 0
    for target in targets:
        # llama-swap deve avere modelli generativi scarichi: evitiamo contesa di RAM
        ssh("curl -s -m 20 -X POST http://127.0.0.1:8080/api/models/unload", timeout=60)
        time.sleep(2)
        rc |= run(target, args.port, args.load_timeout, args.image_max_tokens, args.prompt)
        args.port += 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
