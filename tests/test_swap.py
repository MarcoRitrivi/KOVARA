"""Test del gate Modello quando l'host e' gestito da llama-swap.

Il comportamento finto riproduce quanto osservato sulla Jetson il 2026-11-24:
- /v1/models elenca TUTTI i modelli configurati, anche quelli scaricati;
- /running elenca solo i modelli realmente caricati, con il cmd che contiene
  il percorso del GGUF;
- la prima richiesta a un modello non caricato lo carica (swap) e scarica
  l'altro.

Nota sulla configurazione: dal 2026-11-24 General e Coder condividono MiniCPM5-2B, quindi
fra i due NON c'e' swap. I test di swap usano uno scenario a due modelli diversi (General
su LFM2.5, come prima della decisione) per non perdere la copertura;
test_config_corrente_general_e_coder_condividono_il_modello fissa il comportamento attuale.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from core.db import Database
from core.events import EventBus
from core.experts import ExpertClient
from core.model_manager import ModelManager, ModelUnavailable
from core.resources import ResourceMonitor

from conftest import make_settings

GENERAL_PATH = "/home/jetson/ai/models/lfm2.5-8b-a1b/LFM2.5-8B-A1B-UD-Q3_K_M.gguf"
CODER_PATH = "/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf"

SWAP_MODELS = {
    "general-lfm25": GENERAL_PATH,
    "coder-minicpm5-2b": CODER_PATH,
}
ALIASES = {
    "LFM2.5-8B-A1B-UD-Q3_K_M.gguf": "general-lfm25",
    "MiniCPM5-2B-Q4_K_M.gguf": "coder-minicpm5-2b",
}


def swap_transport(loaded: str = "general-lfm25") -> tuple[httpx.MockTransport, dict]:
    state = {"loaded": loaded}

    def cmd_for(path: str) -> str:
        return (
            "/home/jetson/ai/llama.cpp/build/bin/llama-server\n"
            f"--host 127.0.0.1\n--port 5801\n--model {path}\n--jinja\n"
        )

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path

        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})

        if path == "/v1/models":
            data = [
                {
                    "id": model_id,
                    "object": "model",
                    "owned_by": "llama-swap",
                    "status": {"value": "loaded" if model_id == state["loaded"] else "unloaded"},
                    "meta": {
                        "llamaswap": {
                            "type": "model",
                            "aliases": [k for k, v in ALIASES.items() if v == model_id],
                        }
                    },
                }
                for model_id in SWAP_MODELS
            ]
            return httpx.Response(200, json={"object": "list", "data": data})

        if path == "/running":
            model_id = state["loaded"]
            entry = {
                "model": model_id,
                "state": "ready",
                "cmd": cmd_for(SWAP_MODELS[model_id]),
                "proxy": "http://localhost:5801",
            }
            return httpx.Response(200, json={"running": [entry]})

        if path == "/v1/chat/completions" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            requested = body.get("model", "")
            target = ALIASES.get(requested, requested if requested in SWAP_MODELS else "general-lfm25")
            state["loaded"] = target  # swap reale: il precedente viene scaricato
            message: dict[str, object] = {"role": "assistant"}
            if body.get("tools"):
                message["content"] = ""
                message["tool_calls"] = [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "get_weather", "arguments": '{"citta":"Roma"}'},
                    }
                ]
                finish = "tool_calls"
            else:
                message["content"] = f"risposta da {SWAP_MODELS[target].split('/')[-1]}"
                finish = "stop"
            return httpx.Response(
                200,
                json={
                    "object": "chat.completion",
                    "model": SWAP_MODELS[target],
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 40},
                },
            )

        return httpx.Response(404, json={"error": {"message": "not found"}})

    return httpx.MockTransport(handler), state


async def build_swap_manager(settings, tmp_path: Path):
    # Scenario a due modelli diversi: qui General torna a chiedere LFM2.5 cosi' lo swap
    # fra 'general-lfm25' e 'coder-minicpm5-2b' resta osservabile.
    settings.experts["general"].model_id = "LFM2.5-8B-A1B-UD-Q3_K_M.gguf"
    transport, state = swap_transport()
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    client = ExpertClient(transport=transport)
    monitor = ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    manager = ModelManager(settings, db, bus, client, monitor)
    return manager, db, client, state


async def test_config_corrente_general_e_coder_condividono_il_modello(tmp_path: Path):
    """Con la configurazione reale del 2026-11-24 General e Coder chiedono lo stesso GGUF:
    se il profilo precaricato e' 'coder-minicpm5-2b' entrambi risultano caricati e nessuno
    swap e' necessario. Il lock di host resta perche' un solo modello serve davvero."""
    settings = make_settings(tmp_path)
    assert settings.experts["general"].model_id == settings.experts["coder"].model_id
    transport, state = swap_transport(loaded="coder-minicpm5-2b")
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    client = ExpertClient(transport=transport)
    monitor = ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    manager = ModelManager(settings, db, bus, client, monitor)
    general = await manager.probe("general")
    coder = await manager.probe("coder")
    assert general.swap_loaded is True
    assert coder.swap_loaded is True
    assert general.expected_model == coder.expected_model
    await manager.admit("general")
    try:
        await manager.admit("coder")
    except ModelUnavailable as exc:
        assert exc.reason == "host expert occupato"
    else:
        raise AssertionError("il lock di host non ha bloccato il secondo esperto")
    manager.release("general")
    await client.aclose()
    await db.close()


async def test_llama_swap_ignorato_da_llama_server_direct(tmp_path: Path):
    """Su llama-server diretto /running da' 404: il gate resta su /v1/models."""
    from conftest import fake_llama_transport

    settings = make_settings(tmp_path)
    db = Database(settings.db_path)
    await db.open()
    client = ExpertClient(transport=fake_llama_transport())
    monitor = ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    manager = ModelManager(settings, db, EventBus(persist=db), client, monitor)
    status = await manager.probe("general")
    assert status.swap_managed is False
    assert status.swap_loaded is True
    assert status.matches is True
    await client.aclose()
    await db.close()


async def test_swap_distingue_servibile_da_caricato(settings, tmp_path: Path):
    """Con llama-swap 'servibile' e 'caricato' sono due cose diverse."""
    manager, db, client, state = await build_swap_manager(settings, tmp_path)
    general = await manager.probe("general")
    coder = await manager.probe("coder")

    assert general.swap_managed is True
    assert general.swap_loaded is True
    assert general.matches is True

    # coder e' dichiarato in llama-swap (quindi servibile su richiesta) ma non e'
    # ancora in RAM: il gate lo ammette, la verifica post-risposta controlla il modello
    # effettivamente servito.
    assert coder.swap_managed is True
    assert coder.swap_loaded is False
    assert coder.matches is True
    assert GENERAL_PATH in coder.served_models
    assert CODER_PATH not in coder.served_models

    ok, reason = await manager.evaluate("coder")
    assert ok is True, reason

    await client.aclose()
    await db.close()


async def test_swap_ammette_coder_dopo_il_caricamento(settings, tmp_path: Path):
    manager, db, client, state = await build_swap_manager(settings, tmp_path)
    spec = await manager.admit("coder")
    result = await client.chat(spec, [{"role": "user", "content": "prova"}], max_tokens=32)
    manager.release("coder")

    assert result.model_served == CODER_PATH
    coder = await manager.probe("coder")
    assert coder.swap_loaded is True
    assert CODER_PATH in coder.served_models
    # General e' stato scaricato dallo swap
    general = await manager.probe("general")
    assert general.swap_loaded is False
    assert general.matches is True
    await client.aclose()
    await db.close()


async def test_host_lock_esclude_due_esperti_generativi(settings, tmp_path: Path):
    manager, db, client, state = await build_swap_manager(settings, tmp_path)
    await manager.admit("general")
    try:
        await manager.evaluate("coder")  # valutazione di sola lettura: non prende lock
        try:
            await manager.admit("coder")
        except ModelUnavailable as exc:
            assert exc.reason == "host expert occupato"
        else:
            raise AssertionError("il lock di host non ha bloccato il secondo esperto")
    finally:
        manager.release("general")

    # rilasciato General, coder diventa ammissibile
    admitted = await manager.admit("coder")
    assert admitted.name == "coder"
    manager.release("coder")
    await client.aclose()
    await db.close()


async def test_memory_non_soggetto_al_lock_di_host(settings, tmp_path: Path):
    manager, db, client, state = await build_swap_manager(settings, tmp_path)
    await manager.admit("general")
    memory = await manager.admit("memory")  # base_url diverso: nessun conflitto
    assert memory.name == "memory"
    manager.release("memory")
    manager.release("general")
    await client.aclose()
    await db.close()


async def test_task_con_tools_produce_tool_calls(settings, tmp_path: Path):
    """End-to-end: i tools del task arrivano all'esperto e vengono registrati."""
    import json

    from core.queue import SmartQueue
    from core.router import Router

    transport, state = swap_transport()
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    await bus.start()
    client = ExpertClient(transport=transport)
    monitor = ResourceMonitor(
        min_free_ram_mb=settings.min_free_ram_mb,
        min_free_disk_mb=settings.min_free_disk_mb,
        watch_path=settings.base_dir,
    )
    manager = ModelManager(settings, db, bus, client, monitor)
    queue = SmartQueue(settings, db, bus, Router(manager), manager, client)
    await queue.start()

    task, created = await queue.enqueue(
        "code",
        {
            "prompt": "Che tempo fa a Roma?",
            "max_tokens": 200,
            "tools": [{
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "parameters": {"type": "object",
                                   "properties": {"citta": {"type": "string"}},
                                   "required": ["citta"]},
                },
            }],
        },
        dedupe_key="swap-tools-1",
    )
    assert created is True

    for _ in range(80):
        done = await db.get_task(task.id)
        if done and done.status in ("completed", "failed", "needs_review"):
            break
        await __import__("asyncio").sleep(0.05)

    assert done.status == "completed", done.status
    assert done.expert == "coder"
    result = json.loads(done.result)
    assert result["tool_calls"], result
    assert result["tool_calls"][0]["function"]["name"] == "get_weather"
    assert "MiniCPM5-2B-Q4_K_M.gguf" in (done.model_served or "")

    await queue.stop()
    await bus.stop()
    await client.aclose()
    await db.close()
