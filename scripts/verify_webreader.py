#!/usr/bin/env python3
"""Verifica reale dell'esperto Web Reader (kind="web") contro il Core in esecuzione.

Cosa prova davvero (niente esperti finti):
1. il Core accetta kind="web" (schema OpenAPI);
2. l'esperto webreader e' dichiarato in /experts con modalita' immagine;
3. routing reale: /router/preview kind=web + requires_image -> scelto webreader,
   'general' dichiarato inammissibile (non accetta immagini);
4. budget per kind: senza max_tokens dichiarato il Core usa 1200;
5. TASK ESESGUITO: uno screenshot del nodo Pi viaggia in base64 (nessuna copia sul Core),
   il modello serve il task e la domanda chiusa riceve il valore atteso.

Nessun segreto stampato: la chiave viene dall'ambiente KOVARA_API_KEY.

Uso:
    .venv/bin/python scripts/pi_session_key.py run -- \
        .venv/bin/python scripts/verify_webreader.py
    # screenshot locali da usare (default: quelli del banco di misura webread)
    ... --image /home/marco/test/webread/shots/crop-numeri.png
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import Settings  # noqa: E402

SETTINGS = Settings.load()
TARGETS = SETTINGS.client_targets()
VERIFY: str | bool = os.environ.get("KOVARA_TLS_CA") or TARGETS[0][1]

SHOTS_DIR = Path("/home/marco/test/webread/shots")
# Domande chiuse con valore atteso presente nell'HTML della pagina catturata
# (batteria: /home/marco/test/webread/cases.json, stessa verifica di scripts/valuta.py).
CASES = [
    {"image": "crop-numeri.png", "prompt": "Quanti test pytest sono dichiarati nella pagina? Rispondi con il solo numero.", "expected": "137"},
    {"image": "fixture-1280x900.png", "prompt": "Qual e' il codice di verifica mostrato nella pagina? Rispondi con il solo codice.", "expected": "ROSSO-42"},
    {"image": "crop-architettura.png", "prompt": "Quali indirizzi IP dei nodi sono mostrati? Rispondi con gli IP, separati da virgola.", "expected": "192.168.1.16"},
]

esito: list[tuple[str, bool, str]] = []


def check(nome: str, ok: bool, dettaglio: str = "") -> None:
    esito.append((nome, ok, dettaglio))
    print(f"{'OK   ' if ok else 'FALLITA'} {nome}" + (f" :: {dettaglio}" if dettaglio else ""))


def normalize(text: str) -> str:
    return " ".join(text.replace("**", "").replace("`", "").split()).lower()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", help="sede del Core (default: KOVARA_CORE_URL, poi KOVARA_BASE_URL, poi Settings)")
    parser.add_argument("--image", action="append", help="percorso di uno screenshot locale da usare")
    parser.add_argument("--max-tokens", type=int, default=None, help="budget dichiarato (default: decide il Core)")
    parser.add_argument("--timeout", type=int, default=300, help="secondi massimi di attesa per task")
    args = parser.parse_args()

    key = os.environ.get("KOVARA_API_KEY") or ""
    if not key:
        print("Chiave assente: esegui con scripts/pi_session_key.py run -- ...")
        return 2
    # Precedenza dichiarata: --base-url, poi KOVARA_CORE_URL (quella voluta dall'operatore
    # per il nodo remoto), poi KOVARA_BASE_URL (messa da pi_session_key.py run --, che su
    # questo desktop punta a 127.0.0.1: qui il Core NON e' locale), poi Settings.load().
    base_url = (
        args.base_url
        or os.environ.get("KOVARA_CORE_URL")
        or os.environ.get("KOVARA_BASE_URL")
        or TARGETS[0][0]
    ).rstrip("/")
    headers = {"X-API-Key": key}
    timeout = httpx.Timeout(30.0, read=90.0)

    async with httpx.AsyncClient(base_url=base_url, headers=headers, verify=VERIFY, timeout=timeout) as client:
        print(f"nodo Core : {base_url}")

        # 1. kind dichiarato nello schema dell'API
        schema = (await client.get("/openapi.json")).json()
        kinds = (
            schema.get("components", {}).get("schemas", {}).get("TaskIn", {}).get("properties", {})
            .get("kind", {}).get("enum", [])
        )
        check("Core accetta kind=web (schema TaskIn)", "web" in kinds, f"enum={kinds}")

        # 2. esperto dichiarato
        experts = (await client.get("/experts")).json()
        lista = experts.get("experts", {})
        webreader = lista.get("webreader")
        check("esperto webreader dichiarato nel Core", webreader is not None,
              json.dumps(webreader, ensure_ascii=False)[:300] if webreader else "assente")
        if webreader:
            check("webreader dichiarato installato", webreader.get("installed") is True,
                  f"installed={webreader.get('installed')}")
            vision = lista.get("vision", {})
            check("webreader usa lo stesso modello del Vision (nessuno scambio sulla Jetson)",
                  webreader.get("expected_model") == vision.get("expected_model"),
                  f"webreader={webreader.get('expected_model')} vision={vision.get('expected_model')}")

        # 3. routing reale. requires_image=true e' un gate del Router: puo' essere scelto
        # solo un esperto la cui modalita' dichiara 'image'. Quindi 'chosen=webreader'
        # PROVA che l'immagine e' ammessa; 'general' deve risultare inammissibile.
        preview = (await client.post("/router/preview", json={
            "kind": "web", "requires_image": True,
        })).json()
        motivi = {c["expert"]: c for c in preview.get("candidates", [])}
        check("routing kind=web con immagine -> webreader", preview.get("chosen") == "webreader",
              f"chosen={preview.get('chosen')} motivazione={preview.get('motivation')}")
        check("'general' dichiarato inammissibile per un'immagine",
              motivi.get("general", {}).get("reason") == "non accetta immagini",
              json.dumps(motivi.get("general"), ensure_ascii=False))

        # 4+5. task reale con screenshot in base64
        immagini = args.image or [str(SHOTS_DIR / c["image"]) for c in CASES]
        domande = {Path(p).name: c for p, c in zip(immagini, CASES)}
        for path in immagini:
            p = Path(path)
            if not p.exists():
                check(f"screenshot {p.name} presente", False, f"{p} non trovato")
                continue
            dati = p.read_bytes()
            caso = domande.get(p.name, {})
            atteso = caso.get("expected", "")
            body = {
                "kind": "web",
                "prompt": caso.get("prompt", "Descrivi i valori visibili nella pagina."),
                "image_b64": base64.b64encode(dati).decode("ascii"),
                "dedupe_key": f"verify-webreader-{p.name}-{int(time.time())}",
            }
            if args.max_tokens:
                body["max_tokens"] = args.max_tokens
            t0 = time.time()
            created = await client.post("/tasks", json=body)
            if created.status_code != 200:
                check(f"task per {p.name} accettato", False, f"HTTP {created.status_code}: {created.text[:200]}")
                continue
            task = created.json()["task"]
            budget_usato = task["payload"].get("max_tokens")
            atteso_budget = args.max_tokens or 1200
            check(f"budget per kind=web ({p.name})", budget_usato == atteso_budget, f"max_tokens={budget_usato}")

            task_id = task["id"]
            finished = None
            while time.time() - t0 < args.timeout:
                current = (await client.get(f"/tasks/{task_id}")).json()["task"]
                if current["status"] in {"completed", "failed"}:
                    finished = current
                    break
                await asyncio.sleep(2.0)
            if finished is None:
                check(f"task {p.name} completato entro {args.timeout}s", False, "attesa esaurita")
                continue
            check(f"task {p.name} completato", finished["status"] == "completed",
                  f"esperto={finished.get('expert')} modello={finished.get('model_served')} "
                  f"token={finished.get('completion_tokens')} ms={finished.get('elapsed_ms')}")
            risultato = json.loads(finished.get("result") or "{}")
            content = risultato.get("content") or ""
            reasoning = risultato.get("reasoning") or ""
            check(f"response delivery: content non vuoto ({p.name})", bool(content.strip()),
                  f"finish_reason={risultato.get('finish_reason')} chars_content={len(content)} chars_reasoning={len(reasoning)}")
            check(f"valore atteso centrato ({p.name}): {atteso}", atteso.lower() in normalize(content),
                  f"content={content[:220]!r}")
            print(f"     -> {content[:400]}")

    fallite = [e for e in esito if not e[1]]
    print(f"\nriepilogo: {len(esito) - len(fallite)}/{len(esito)} verifiche superate")
    for nome, _ok, dettaglio in fallite:
        print(f"  FALLITA: {nome} :: {dettaglio}")
    return 1 if fallite else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
