"""Test Vision/OCR (Fase 3): validazione immagini, routing e messaggio multimodale.

Nessuna chiamata alla Jetson: il server finto di conftest riceve davvero il
contenuto multimodale e lo riporta nella risposta, quindi si verifica che
l'immagine arrivi al modello e che un esperto testuale non la riceva mai.
"""

import base64
from pathlib import Path

import httpx
import pytest

from core.api import CoreRuntime, create_app
from core.config import ExpertSpec
from core.images import (
    ImageError,
    describe_image,
    load_image_b64,
    multimodal_content,
    read_image_b64,
    resolve_image_path,
)
from core.security import generate_api_key
from tests.conftest import fake_llama_transport, make_settings

VISION_GGUF = "/home/jetson/ai/models/minicpm-v-4.7-1b/MiniCPM-V-4_7-1B-Q4_K_M.gguf"
OCR_GGUF = "/home/jetson/ai/models/minicpm-ocr-1.0/MiniCPM-OCR-1_0-Q4_K_M.gguf"

# PNG minimo valido (1x1 pixel) — stessi magic bytes di un PNG reale.
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def write_png(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "sample.png"
    path.write_bytes(PNG_1PX)
    return path


# ---------------- validazione immagini ----------------

def test_percorso_entro_base_dir_accettato(tmp_path):
    png = write_png(tmp_path / "data" / "testimg")
    resolved = resolve_image_path("data/testimg/sample.png", tmp_path)
    assert resolved == png.resolve()


def test_percorso_fuori_dalle_cartelle_consentite_rifiutato(tmp_path):
    outside = tmp_path.parent / "fuori.png"
    outside.write_bytes(PNG_1PX)
    with pytest.raises(ImageError, match="fuori dalle cartelle consentite"):
        resolve_image_path(str(outside), tmp_path)


def test_cartella_extra_autorizzata_funciona(tmp_path):
    extra = tmp_path.parent / "extra"
    extra.mkdir(exist_ok=True)
    (extra / "foto.png").write_bytes(PNG_1PX)
    resolved = resolve_image_path(str(extra / "foto.png"), tmp_path, [str(extra)])
    assert resolved.name == "foto.png"


def test_contenuto_non_immagine_rifiutato(tmp_path):
    fake = tmp_path / "truffa.png"
    fake.write_text("non sono un'immagine", encoding="utf-8")
    # resolve_image_path verifica solo il percorso: il contenuto viene verificato
    # quando l'immagine viene descritta/caricata.
    with pytest.raises(ImageError, match="non riconosciuto come immagine"):
        describe_image(image_path=str(fake), base_dir=tmp_path)


def test_estensione_incoerente_rifiutata(tmp_path):
    jpg_con_contenuto_png = tmp_path / "inganno.jpg"
    jpg_con_contenuto_png.write_bytes(PNG_1PX)
    with pytest.raises(ImageError, match="contenuto image/png"):
        describe_image(image_path=str(jpg_con_contenuto_png), base_dir=tmp_path)


def test_oltre_dimensione_massima_rifiutato(tmp_path):
    big = tmp_path / "grande.png"
    big.write_bytes(PNG_1PX)
    with pytest.raises(ImageError, match="superano il limite"):
        describe_image(image_path=str(big), base_dir=tmp_path, max_bytes=8)


def test_base64_accettato_e_descrittore_salva_contenuto(tmp_path):
    descriptor = describe_image(image_b64=base64.b64encode(PNG_1PX).decode(), base_dir=tmp_path)
    assert descriptor["mime"] == "image/png"
    assert "b64" in descriptor and "path" not in descriptor
    b64, mime = read_image_b64(descriptor)
    assert base64.b64decode(b64) == PNG_1PX and mime == "image/png"


def test_descrittore_con_percorso_legge_al_lettura(tmp_path):
    png = write_png(tmp_path / "data" / "testimg")
    descriptor = describe_image(image_path=str(png), base_dir=tmp_path)
    assert descriptor["path"] == str(png.resolve()) and "b64" not in descriptor
    b64, mime = read_image_b64(descriptor)
    assert base64.b64decode(b64) == PNG_1PX


def test_multimodale_e_path_e_b64_insieme_errore(tmp_path):
    png = write_png(tmp_path / "data")
    with pytest.raises(ImageError, match="non entrambi"):
        describe_image(image_path=str(png), image_b64="AAAA", base_dir=tmp_path)
    with pytest.raises(ImageError, match="nessuna immagine"):
        describe_image(base_dir=tmp_path)
    with pytest.raises(ImageError, match="non decodificabile"):
        load_image_b64("!!!!non-base64!!!!")


def test_contenuto_multimodale_formattato_openai():
    content = multimodal_content("leggi", "QUJD", "image/png")
    assert content[0] == {"type": "text", "text": "leggi"}
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


# ---------------- routing consapevole delle immagini ----------------

def _settings_with_vision_served(tmp_path, loaded_model: str):
    settings = make_settings(tmp_path)
    for name in ("vision", "ocr"):
        spec = ExpertSpec(**settings.experts[name].model_dump())
        spec.installed = True
        settings.experts[name] = spec
    return settings


async def _preview(core: CoreRuntime, kind: str, requires_image: bool) -> dict:
    return await core.router.preview(kind, None, requires_image)


async def test_senza_experto_vision_caricato_il_fallback_testuale_e_ammissibile(tmp_path):
    settings = make_settings(tmp_path)  # modello servito = LFM2.5 (General)
    core = CoreRuntime(settings, transport=fake_llama_transport())
    await core.startup()
    try:
        preview = await _preview(core, "vision", requires_image=False)
        assert preview["chosen"] == "general"  # fallback dichiarato
        preview_img = await _preview(core, "vision", requires_image=True)
        assert preview_img["chosen"] is None
        reasons = {c["expert"]: c["reason"] for c in preview_img["candidates"]}
        assert "non accetta immagini" in reasons.values()
    finally:
        await core.shutdown()


# ---------------- flusso end-to-end con immagine ----------------

@pytest.fixture
async def vision_client(tmp_path):
    """Core con Vision installato E realmente servito dal server finto."""
    settings = make_settings(tmp_path)
    spec = ExpertSpec(**settings.experts["vision"].model_dump())
    spec.installed = True
    settings.experts["vision"] = spec
    png = write_png(settings.base_dir / "data" / "testimg")
    core = CoreRuntime(settings, transport=fake_llama_transport(loaded_model=VISION_GGUF))
    app = create_app(settings, runtime=core)
    key = generate_api_key("kovara-test", settings.keys_path)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core"
        ) as client:
            yield client, key, png


async def test_task_vision_porta_limmagine_al_modello(vision_client):
    client, key, png = vision_client
    headers = {"X-API-Key": key}

    created = (await client.post("/tasks", headers=headers, json={
        "kind": "vision",
        "prompt": "descrivi le forme",
        "image_path": "data/testimg/sample.png",
        "max_tokens": 200,
    })).json()
    task_id = created["task"]["id"]

    task = None
    for _ in range(160):
        task = (await client.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
        if task["status"] in ("completed", "failed"):
            break
        await __import__("asyncio").sleep(0.05)

    assert task and task["status"] == "completed", task
    assert task["expert"] == "vision"
    assert task["model_served"].endswith("MiniCPM-V-4_7-1B-Q4_K_M.gguf")
    # in coda c'e' il percorso, non il base64
    assert task["payload"]["image"]["path"] == str(png.resolve())
    assert "b64" not in task["payload"]["image"]
    # il server ha ricevuto testo + image_url
    result = __import__("json").loads(task["result"])
    assert "[immagine 1: data:image/png" in result["content"]
    assert "descrivi le forme" in result["content"]


async def test_ocr_non_servito_cade_su_vision_con_fallback_dichiarato(vision_client):
    """Kind ocr con solo Vision caricato: Vision e' nella catena di fallback di ocr
    e accetta immagini. Il task deve completare su Vision, con la motivazione del
    fallback registrata nel task (nessuna scelta occulta)."""
    client, key, _ = vision_client
    headers = {"X-API-Key": key}
    created = (await client.post("/tasks", headers=headers, json={
        "kind": "ocr", "prompt": "trascrivi", "image_path": "data/testimg/sample.png"
    })).json()
    task_id = created["task"]["id"]

    task = None
    for _ in range(160):
        task = (await client.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
        if task["status"] in ("completed", "failed"):
            break
        await __import__("asyncio").sleep(0.05)

    assert task and task["status"] == "completed", task
    assert task["expert"] == "vision"
    assert "fallback dopo ocr" in task["notes"]
    assert "[immagine 1: data:image/png" in __import__("json").loads(task["result"])["content"]


async def test_percorso_immagine_non_consentito_rifiutato_subito(vision_client):
    client, key, _ = vision_client
    headers = {"X-API-Key": key}
    response = await client.post("/tasks", headers=headers, json={
        "kind": "vision", "prompt": "x", "image_path": "/etc/passwd"
    })
    assert response.status_code == 400
    assert "cartelle consentite" in response.json()["detail"]


async def test_generico_con_immagine_non_finit_sul_modello_testuale(vision_client):
    """kind=general + immagine: General non dichiara modalita' image, quindi il
    task fallisce invece di ricevere un'immagine che non puo' leggere."""
    client, key, _ = vision_client
    headers = {"X-API-Key": key}
    created = (await client.post("/tasks", headers=headers, json={
        "kind": "general", "prompt": "ciao", "image_path": "data/testimg/sample.png"
    })).json()
    task_id = created["task"]["id"]

    task = None
    for _ in range(160):
        task = (await client.get(f"/tasks/{task_id}", headers=headers)).json()["task"]
        if task["status"] in ("completed", "failed"):
            break
        await __import__("asyncio").sleep(0.05)

    assert task and task["status"] == "failed", task
    assert "non accetta immagini" in (task["error"] or "")
