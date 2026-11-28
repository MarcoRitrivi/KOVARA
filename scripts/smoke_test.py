#!/usr/bin/env python3
"""Smoke test del KOVARA Core contro i servizi reali della rete LAN.

Non stampa segreti: legge la API key dal file 0600 e la usa solo in memoria.
Richiede il Core in esecuzione (scripts/run_core.sh).

Uso:
    .venv/bin/python scripts/smoke_test.py [--prompt "testo"] [--no-llm]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import Settings  # noqa: E402
from core.security import verify_api_key  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description="Smoke test KOVARA Core")
    parser.add_argument("--prompt", default="Rispondi con una sola parola: rosso o blu?")
    parser.add_argument("--max-tokens", type=int, default=256,
                        help="budget token del task (LFM2.5 e' un modello ragionante: con 64 "
                             "token la risposta finisce nel reasoning e content resta vuoto)")
    parser.add_argument("--no-llm", action="store_true", help="non inviare task all'esperto")
    args = parser.parse_args()

    settings = Settings.load()
    # trasporto derivato dagli Settings reali (http o https con il certificato locale come CA)
    base, verify = settings.client_targets()[0]

    from core.security import generate_api_key, verify_api_key  # noqa: PLC0415
    async with httpx.AsyncClient(base_url=base, timeout=90.0, verify=verify) as client:
        health = await client.get("/health")
        print(f"[smoke] GET /health -> {health.status_code} {health.json()}")
        if health.status_code != 200:
            return 1

        anon = await client.get("/experts")
        print(f"[smoke] GET /experts senza chiave -> {anon.status_code} (atteso 401)")

        # Il file chiavi conserva solo il digesto SHA-256: il valore in chiaro non e'
        # recuperabile, quindi qui si crea una chiave TEMPORANEA con nome univoco,
        # usata per la prova e revocata alla fine. Nessuna rotazione delle chiavi
        # gia' in uso (es. quella dell'estensione Pi).
        from core.security import generate_api_key, list_keys, revoke_api_key, verify_api_key  # noqa: PLC0415
        smoke_name = f"kovara-smoke-{int(time.time())}"
        plain = generate_api_key(smoke_name, settings.keys_path, rotate_existing=False)
        assert verify_api_key(plain, settings.keys_path) == smoke_name
        headers = {"X-API-Key": plain}
        print(f"[smoke] chiave temporanea '{smoke_name}' creata (revocata al termine)")

        experts = await client.get("/experts?refresh=true", headers=headers)
        data = experts.json()["experts"]
        print(f"[smoke] GET /experts -> {experts.status_code}")
        for name, item in data.items():
            print(
                f"        {name:8s} healthy={item['healthy']} installed={item['installed']} "
                f"matches={item['matches']} served={item['served_models']}"
            )

        resources = await client.get("/resources", headers=headers)
        snap = resources.json()
        print(f"[smoke] GET /resources -> {snap['snapshot']['ram_available_mb']:.0f} MB liberi, "
              f"ammitted={snap['admitted']} reasons={snap['reasons']}")

        preview = await client.post("/router/preview", headers=headers,
                                    json={"kind": "code"})
        data = preview.json()
        print(f"[smoke] POST /router/preview kind=code -> scelto={data['chosen']}")
        for item in data["candidates"]:
            print(f"        {item['expert']}: {item['admissible']} ({item['reason']})")

        stats = await client.get("/memory/stats", headers=headers)
        body = stats.json()
        print(f"[smoke] GET /memory/stats -> {stats.status_code} documenti={body.get('documents')} "
              f"chunk={body.get('chunks')} vettori={body.get('vectors')}")

        search = await client.post("/memory/search?query=llama-swap+modello+Jetson&limit=3", headers=headers)
        found = search.json()
        print(f"[smoke] POST /memory/search -> {search.status_code} mode={found.get('mode')} "
              f"risultati={len(found.get('results', []))}")
        for item in found.get("results", []):
            print(f"        {item['rank']}. {item['source']} v{item['doc_version']} "
                  f"bm25={item['score_fts_bm25']} cosine={item['score_cosine']}")
        if found.get("notes"):
            print(f"        note: {' | '.join(found['notes'])}")
        if found.get("conflicts"):
            print(f"        conflitti dichiarati: {found['conflicts']}")

        if not args.no_llm:
            task = (await client.post(
                "/tasks", headers=headers,
                json={"kind": "general", "prompt": args.prompt, "max_tokens": args.max_tokens,
                      "dedupe_key": f"smoke-{int(time.time())}"},
            )).json()["task"]
            print(f"[smoke] POST /tasks -> id={task['id']} stato={task['status']}")
            for _ in range(120):
                found = (await client.get(f"/tasks/{task['id']}", headers=headers)).json()["task"]
                if found["status"] in ("completed", "failed"):
                    break
                await asyncio.sleep(0.5)
            print(f"[smoke] task stato={found['status']} esperto={found['expert']} "
                  f"modello_servito={found['model_served']} ms={found['elapsed_ms']} "
                  f"token={found['completion_tokens']}")
            if found["result"]:
                payload = json.loads(found["result"])
                content = payload.get("content", "")
                reasoning = payload.get("reasoning") or ""
                print(f"[smoke] contenuto: {content[:120]}")
                if payload.get("degraded"):
                    print(f"[smoke] degradazione dichiarata dal Core: {payload['degraded']} "
                          f"(finish_reason={payload.get('finish_reason')})")
                if not content.strip() and reasoning.strip():
                    print(f"[smoke] ATTENZIONE: content vuoto, risposta finita nel reasoning "
                          f"({len(reasoning)} caratteri, max_tokens={args.max_tokens}). "
                          f"Aumenta --max-tokens o usa un modello non ragionante.")
            if found["error"]:
                print(f"[smoke] errore: {found['error'][:200]}")

        events = (await client.get("/events?limit=8", headers=headers)).json()["events"]
        print("[smoke] ultimi eventi:", ", ".join(e["type"] for e in events))

    revoked = revoke_api_key(smoke_name, settings.keys_path)
    remaining = [k["name"] for k in list_keys(settings.keys_path) if not k["revoked"]]
    print(f"[smoke] chiave temporanea '{smoke_name}' revocata ({revoked} record). "
          f"Chiavi ancora attive nel file: {len(remaining)} (nessuna rotazione di chiavi preesistenti)")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
