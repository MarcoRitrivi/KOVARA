"""Test dell'esperto immagine (role='image', sd-server di stable-diffusion.cpp).

Il transport finto riproduce il comportamento DOCUMENTATO di sd-server:
- `/health` NON esiste (404) -> il Core riprova `/sdcpp/v1/models/status`;
- `/v1/models` dichiara `sd-cpp-local` quando un modello e' configurato;
- `POST /sdapi/v1/txt2img` risponde `{images: [base64 PNG], parameters, info}`.

Nessuna chiamata alla Jetson: qui si verifica il comportamento del Core
(validazione, scrittura su disco, gate sul modello, dichiarazioni di degrado).
La prova reale su sd-server e' un passo separato, dichiarato in STATO.md.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import zlib

import httpx
import pytest

from core.api import TaskIn
from core.config import ExpertSpec
from core.db import Database
from core.events import EventBus
from core.experts import ExpertClient
from core.model_manager import ModelManager
from core.queue import SmartQueue
from core.resources import ResourceMonitor
from core.router import NoExpertAvailable, Router

from test_queue import build, teardown, wait_status

SD_MODEL_ID = "sd-cpp-local"


def make_png(color: tuple[int, int, int] = (255, 0, 0)) -> bytes:
    """PNG 1x1 costruito a mano: magic reale, non un file di testo chiamato .png."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)  # 1x1, 8 bit, RGB
    raw = b"\x00" + bytes(color)  # filtro None + un pixel
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


PNG_BYTES = make_png()
PNG_B64 = base64.b64encode(PNG_BYTES).decode()


def sd_transport(
    served_model: str = SD_MODEL_ID,
    images: list[str] | None = None,
    reject_txt2img: bool = False,
    model_in_txt2img: str | None = None,
) -> tuple[httpx.MockTransport, dict]:
    """Riproduce sd-server. Restituisce anche il log delle richieste ricevute."""
    seen: dict[str, object] = {"txt2img_body": None, "calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen["calls"].append(f"{request.method} {path}")

        if path == "/health":
            # sd-server non espone /health: e' il caso reale osservato nella documentazione.
            return httpx.Response(404, json={"error": "not found"})
        if path == "/sdcpp/v1/models/status":
            return httpx.Response(
                200, json={"configured": True, "recipe": "sd1.5", "components": {"diffusion_model": "sd1.5.gguf"}}
            )
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": served_model}]})
        if path == "/sdapi/v1/txt2img":
            if reject_txt2img:
                return httpx.Response(503, json={"error": "No current model is configured", "code": "model_not_loaded"})
            body = json.loads(request.content.decode())
            seen["txt2img_body"] = body
            return httpx.Response(
                200,
                json={
                    "images": [PNG_B64] if images is None else images,
                    "parameters": {"steps": body.get("steps"), "cfg_scale": body.get("cfg_scale")},
                    "info": "",
                    **({"model": model_in_txt2img} if model_in_txt2img else {}),
                },
            )
        return httpx.Response(404, json={"error": f"path {path} non prevista"})

    return httpx.MockTransport(handler), seen


def enable_image_expert(settings, model_id: str = SD_MODEL_ID) -> None:
    spec = settings.experts["image"]
    spec.installed = True
    spec.model_id = model_id
    # base_url diversa da quella llama-swap: il lock di host del ModelManager e' per URL
    spec.base_url = "http://fake-sd-server"


async def test_health_usa_il_sondio_alternativo_di_sd_server(settings, tmp_path):
    settings.experts["image"].model_id = None
    transport, _ = sd_transport()
    client = ExpertClient(transport=transport)
    settings.experts["image"].base_url = "http://fake-sd-server"
    health = await client.health(settings.experts["image"])
    assert health["ok"] is True
    assert health["probe"] == "/sdcpp/v1/models/status"
    assert "/health = 404" in health["detail"]
    await client.aclose()


async def test_probe_dichiara_il_modello_servito_e_il_match(settings, tmp_path):
    enable_image_expert(settings)
    transport, _ = sd_transport()
    client = ExpertClient(transport=transport)
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    monitor = ResourceMonitor(min_free_ram_mb=1, min_free_disk_mb=1, watch_path=settings.base_dir)
    manager = ModelManager(settings, db, bus, client, monitor)

    status = await manager.probe("image")
    assert status.healthy is True
    assert status.served_models == [SD_MODEL_ID]
    assert status.matches is True

    admitted, reason = await manager.evaluate("image")
    assert admitted is True, reason

    await client.aclose()
    await db.close()


async def test_task_image_completa_e_scrive_un_png_valido(settings, tmp_path):
    enable_image_expert(settings)
    transport, seen = sd_transport()
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()

    task, _ = await queue.enqueue(
        "image",
        {
            "prompt": "logo minimalista azzurro per studio dentistico",
            "negative_prompt": "low quality, watermark",
            "steps": 7,
            "cfg_scale": 6.0,
            "width": 512,
            "height": 512,
            "seed": 42,
        },
    )
    done = await wait_status(db, task.id, "completed")

    assert done.expert == "image"
    assert done.model_served == SD_MODEL_ID
    result = json.loads(done.result)
    assert result["degraded"] is None
    assert len(result["images"]) == 1

    descriptor = result["images"][0]
    assert descriptor["format"] == "png"
    path = settings.base_dir / descriptor["path"]
    assert path.exists(), f"file non scritto: {path}"
    assert path.parent == settings.image_gen_dir

    written = path.read_bytes()
    assert written.startswith(b"\x89PNG\r\n\x1a\n")
    assert hashlib.sha256(written).hexdigest() == descriptor["sha256"]
    assert descriptor["bytes"] == len(written)

    # Il base64 non finisce nel risultato: solo il descrittore.
    assert PNG_B64 not in done.result
    assert "b64_json" not in done.result

    # Parametri passati a txt2img (non quelli del Core per la chat)
    body = seen["txt2img_body"]
    assert body["steps"] == 7 and body["seed"] == 42 and body["width"] == 512
    assert body["negative_prompt"] == "low quality, watermark"
    assert "max_tokens" not in body

    await teardown(queue, db, bus, client)


async def test_parametri_default_del_core_usati_quando_non_dichiarati(settings, tmp_path):
    enable_image_expert(settings)
    transport, seen = sd_transport()
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()

    task, _ = await queue.enqueue("image", {"prompt": "una sala d'attesa moderna"})
    done = await wait_status(db, task.id, "completed")
    body = seen["txt2img_body"]
    assert body["steps"] == settings.image_gen_default_steps
    assert body["cfg_scale"] == settings.image_gen_default_cfg
    assert body["width"] == settings.image_gen_default_width
    assert body["height"] == settings.image_gen_default_height
    # seed non dichiarato: non viene inviato (il server sceglie il proprio)
    assert "seed" not in body
    assert json.loads(done.result)["degraded"] is None

    await teardown(queue, db, bus, client)


async def test_modello_non_dichiarato_blocca_il_task_all_ammissione(settings, tmp_path):
    # 'modello fantasma': il Core dichiara un GGUF, sd-server ne carica un altro.
    # Il gate scatta prima di generare (probe -> matches=False), motivo dichiarato.
    enable_image_expert(settings, model_id="flux-2-klein-4b-Q4_0.gguf")
    transport, seen = sd_transport(served_model=SD_MODEL_ID)
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()

    task, _ = await queue.enqueue("image", {"prompt": "un modello non quello dichiarato"})
    failed = await wait_status(db, task.id, "failed")

    assert "modello richiesto non caricato" in (failed.error or "")
    assert "sdapi/v1/txt2img" not in seen["calls"], "generation started despite the gate"
    assert not settings.image_gen_dir.exists() or not list(settings.image_gen_dir.glob("*.png"))

    await teardown(queue, db, bus, client)


async def test_modello_diverso_nella_risposta_non_viene_salvato(settings, tmp_path):
    # Secondo livello: il gate passa (il server dichiara il modello atteso), ma la
    # singola risposta txt2img dichiara un altro modello: il PNG NON viene salvato.
    enable_image_expert(settings)
    transport, _ = sd_transport(model_in_txt2img="un-altro-modello.gguf")
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()

    task, _ = await queue.enqueue("image", {"prompt": "risposta con modello inatteso"})
    failed = await wait_status(db, task.id, "failed")
    assert "model_mismatch" in (failed.error or "")
    assert not settings.image_gen_dir.exists() or not list(settings.image_gen_dir.glob("*.png"))

    await teardown(queue, db, bus, client)


async def test_zero_immagini_completa_ma_degradato_dichiarato(settings, tmp_path):
    enable_image_expert(settings)
    transport, _ = sd_transport(images=[])
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()

    task, _ = await queue.enqueue("image", {"prompt": "nessuna immagine in risposta"})
    done = await wait_status(db, task.id, "completed")
    result = json.loads(done.result)
    assert result["degraded"] == "nessuna_immagine_ricevuta"
    assert result["images"] == []

    await teardown(queue, db, bus, client)


async def test_errore_del_server_non_finge_un_successo(settings, tmp_path):
    enable_image_expert(settings)
    transport, _ = sd_transport(reject_txt2img=True)
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()

    task, _ = await queue.enqueue("image", {"prompt": "modello non caricato"})
    failed = await wait_status(db, task.id, "failed")
    assert "model_not_loaded" in (failed.error or "") or "503" in (failed.error or "")

    await teardown(queue, db, bus, client)


async def test_nessuna_sovrascrittura_di_un_png_esistente(settings, tmp_path):
    enable_image_expert(settings)
    transport, _ = sd_transport()
    queue, db, bus, client, _ = await build(settings, transport, tmp_path)
    await queue.start()
    settings.image_gen_dir.mkdir(parents=True, exist_ok=True)

    task, _ = await queue.enqueue("image", {"prompt": "prima immagine"})
    primo = await wait_status(db, task.id, "completed")
    primo_path = settings.base_dir / json.loads(primo.result)["images"][0]["path"]
    originale = primo_path.read_bytes()

    # Forza lo stesso nome: il Core deve scrivere altrove, non sovrascrivere.
    task2, _ = await queue.enqueue("image", {"prompt": "seconda immagine"})
    secondo = await wait_status(db, task2.id, "completed")
    secondo_path = settings.base_dir / json.loads(secondo.result)["images"][0]["path"]

    assert secondo_path != primo_path
    assert primo_path.read_bytes() == originale

    await teardown(queue, db, bus, client)


async def test_router_non_usa_un_esperto_testuale_per_generare(settings, tmp_path):
    # 'image' non installato: niente caduta su general/coder (sarebbe una risposta falsa)
    settings.experts["image"].installed = False
    transport, _ = sd_transport()
    client = ExpertClient(transport=transport)
    db = Database(settings.db_path)
    await db.open()
    bus = EventBus(persist=db)
    monitor = ResourceMonitor(min_free_ram_mb=1, min_free_disk_mb=1, watch_path=settings.base_dir)
    manager = ModelManager(settings, db, bus, client, monitor)
    router = Router(manager)

    with pytest.raises(NoExpertAvailable) as exc:
        await router.select("image")
    assert "image" in str(exc.value)

    await client.aclose()
    await db.close()


def test_api_rifiuta_parametri_di_generazione_fuori_scala():
    with pytest.raises(ValueError):
        TaskIn(kind="image", prompt="x", steps=0)
    with pytest.raises(ValueError):
        TaskIn(kind="image", prompt="x", width=32)
    with pytest.raises(ValueError):
        TaskIn(kind="image", prompt="x", cfg_scale=99.0)
    with pytest.raises(ValueError):
        TaskIn(kind="image", prompt="x", count=9)
    # questi invece sono ammessi
    body = TaskIn(kind="image", prompt="x", steps=20, cfg_scale=6.0, width=512, height=512, seed=-1)
    assert body.seed == -1
