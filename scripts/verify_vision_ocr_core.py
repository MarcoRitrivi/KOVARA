#!/usr/bin/env python3
"""Prova reale di Vision e OCR attraverso il KOVARA Core (Fase 3).

Cosa verifica davvero:
- il gate del ModelManager ammette vision/ocr solo se llama-swap li dichiara;
- il Router sceglie l'esperto e registra la motivazione;
- l'immagine arriva al modello nel formato multimodale OpenAI;
- la coda completa il task e registra token/tempo/modello servito.

Perche' una coda separata: il Core "vero" puo' restare in esecuzione sul suo DB.
Qui db_path, keys_path e log_path puntano a una cartella temporanea, cosi' questa
prova non scrive nella coda di produzione. Gli esperti restano quelli reali di
config/experts.json (Jetson inclusa) e nessun modello viene scaricato o fermato:
al termine viene chiamato SOLO llama-swap POST /api/models/unload (scarica i
modelli generativi; llama-embed.service Nomic non viene toccato).

Uso:
    .venv/bin/python scripts/verify_vision_ocr_core.py
    .venv/bin/python scripts/verify_vision_ocr_core.py --which vision --keep-models
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from core.api import CoreRuntime  # noqa: E402
from core.config import Settings  # noqa: E402
from core.images import describe_image  # noqa: E402

SWAP_UNLOAD_URL = "http://192.168.1.24:8080/api/models/unload"

CASES = [
    {
        "kind": "vision",
        "image": ROOT / "data" / "testimg" / "forme.png",
        "prompt": (
            "What shapes are in this image? For each shape give its geometry, colour "
            "and position (left/right/top/bottom). Answer in English."
        ),
        "expected": [["rosso", "red"], ["cerchio", "circle"], ["blu", "blue"], ["quadrat", "square"]],
    },
    {
        "kind": "ocr",
        "image": ROOT / "data" / "testimg" / "testo.png",
        "prompt": "Trascrivi esattamente il testo visibile nell'immagine, senza commenti.",
        "expected": [["kovara"], ["42"]],
    },
]


def verdict(text: str, expected: list[list[str]]) -> dict[str, Any]:
    lowered = (text or "").lower()
    hits = {"/".join(group): any(word in lowered for word in group) for group in expected}
    return {"score": f"{sum(hits.values())}/{len(hits)}", "all_found": all(hits.values()), "groups": hits}


async def run_case(core: CoreRuntime, case: dict[str, Any], wait_s: int) -> dict[str, Any]:
    settings = core.settings
    print(f"\n=== {case['kind']} ({case['image'].name}) ===")
    descriptor = describe_image(image_path=str(case["image"]), base_dir=settings.base_dir)
    print(f"descrittore immagine: path={descriptor['path']} mime={descriptor['mime']} {descriptor['bytes']} byte")

    payload = {
        "prompt": case["prompt"],
        "system": None,
        "max_tokens": 400,
        "temperature": 0.2,
        "tools": None,
        "image": descriptor,
    }
    task, created = await core.queue.enqueue(case["kind"], payload, priority=8)
    print(f"task {task.id} {'creato' if created else 'esistente'} (stato {task.status})")

    deadline = time.time() + wait_s
    current = task
    while time.time() < deadline:
        current = await core.db.get_task(task.id) or current
        if current.status in ("completed", "failed", "needs_review", "cancelled"):
            break
        await asyncio.sleep(1.5)

    print(f"stato finale: {current.status} | esperto: {current.expert} | modello: {current.model_served}")
    print(f"motivazione router: {current.notes}")
    if current.error:
        print(f"errore: {current.error}")
    if current.status != "completed":
        return {"kind": case["kind"], "ok": False, "reason": f"stato {current.status}: {current.error}"}

    result = json.loads(current.result or "{}")
    check = verdict(result.get("content", ""), case["expected"])
    print(f"tempo: {current.elapsed_ms} ms | token: {current.prompt_tokens} -> {current.completion_tokens}")
    print(f"contenuto: {(result.get('content') or '')[:500]}")
    print(f"verdetto attese: {check['score']} -> {check['groups']}")
    return {
        "kind": case["kind"],
        "ok": bool(check["all_found"]),
        "expert": current.expert,
        "model_served": current.model_served,
        "elapsed_ms": current.elapsed_ms,
        "completion_tokens": current.completion_tokens,
        "verdetto": check,
        "content": (result.get("content") or "")[:500],
    }


async def main_async(which: str, wait_s: int, keep_models: bool) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="kovara_verify_core_"))
    settings = Settings.load().model_copy(
        update={"db_path": tmp / "kovara.db", "keys_path": tmp / "api_keys.json",
                "log_path": tmp / "kovara.log", "worker_count": 1}
    )
    print(f"coda temporanea isolata: {tmp}")

    core = CoreRuntime(settings)
    await core.startup()
    results: list[dict[str, Any]] = []
    try:
        status = await core.manager.status(refresh=True)
        print("\n=== esperti (probe reale) ===")
        for name, st in status.items():
            print(f"{name:9s} healthy={st['healthy']} installed={st['installed']} "
                  f"matches={st['matches']} swap_loaded={st['swap_loaded']} atteso={st['expected_model']}")

        for case in CASES:
            if which not in ("all", case["kind"]):
                continue
            if not case["image"].exists():
                print(f"immagine mancante: {case['image']} (esegui scripts/make_test_images.py)")
                return 2
            results.append(await run_case(core, case, wait_s))
    finally:
        await core.shutdown()
        if not keep_models:
            try:
                async with httpx.AsyncClient(timeout=60) as client:
                    response = await client.post(SWAP_UNLOAD_URL)
                    print(f"\nunload modelli generativi su llama-swap: HTTP {response.status_code}")
            except Exception as exc:  # noqa: BLE001
                print(f"\nunload non riuscito ({exc}): i modelli restano in RAM sulla Jetson")
        async with httpx.AsyncClient(timeout=20) as client:
            running = (await client.get("http://192.168.1.24:8080/running")).json()
            embed = (await client.get("http://192.168.1.24:8081/health")).status_code
        print(f"llama-swap /running: {[m.get('model') for m in running.get('running', [])] or 'nessuno'}")
        print(f"llama-embed (Nomic, 8081) HTTP: {embed}")

    report = tmp / "verifica_core.json"
    report.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nreport: {report}")
    print("RIASSUNTO:", "; ".join(f"{r['kind']}={'ok' if r['ok'] else 'FALLITO'}" for r in results))
    return 0 if results and all(r["ok"] for r in results) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Prova reale Vision/OCR attraverso il KOVARA Core")
    parser.add_argument("--which", choices=["all", "vision", "ocr"], default="all")
    parser.add_argument("--wait-s", type=int, default=420, help="secondi massimi di attesa per task")
    parser.add_argument("--keep-models", action="store_true",
                        help="non scaricare i modelli al termine (llama-swap lo fa da solo col ttl)")
    args = parser.parse_args()
    return asyncio.run(main_async(args.which, args.wait_s, args.keep_models))


if __name__ == "__main__":
    raise SystemExit(main())
