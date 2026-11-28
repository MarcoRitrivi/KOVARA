"""Fixture condivise nei test KOVARA.

Nessuna chiamata reale alla Jetson nei test: il server finto riproduce il
comportamento OSSERVATO sul server reale, incluso il fatto che llama-server
risponde sempre con il modello caricato ignorando l'id richiesto.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import httpx
import pytest

from core.config import ExpertSpec, Settings

REPO_DIR = Path(__file__).resolve().parent.parent
# Il modello servito dal server finto e' quello realmente in preload sulla Jetson:
# MiniCPM5-2B dal 2026-11-24 (decisione operatore: un solo modello per Coder e General).
LOADED_MODEL_PATH = "/home/jetson/ai/models/minicpm5-2b/MiniCPM5-2B-Q4_K_M.gguf"
EMBED_MODEL_PATH = "/home/jetson/ai/models/embeddings/nomic-embed-text-v1.5.Q4_K_M.gguf"


def make_settings(tmp_path: Path) -> Settings:
    raw = json.loads((REPO_DIR / "config" / "experts.json").read_text(encoding="utf-8"))
    specs: dict[str, ExpertSpec] = {}
    for name, data in raw.items():
        data = dict(data)
        data.setdefault("name", name)
        if data.get("role") == "embeddings":
            data["base_url"] = "http://fake-memory"
        else:
            data["base_url"] = "http://fake-expert"
        specs[name] = ExpertSpec(**data)

    return Settings(
        base_dir=tmp_path,
        db_path=tmp_path / "data" / "kovara.db",
        keys_path=tmp_path / "data" / "api_keys.json",
        log_path=tmp_path / "data" / "logs" / "kovara.log",
        experts_config=tmp_path / "config" / "experts.json",
        experts=specs,
        health_cache_ttl_s=0.0,
        queue_wake_timeout_s=0.2,
        worker_count=1,
        min_free_ram_mb=1,
        min_free_disk_mb=1,
    )


def fake_vector(text: str, dim: int = 16) -> list[float]:
    """Vettore deterministico bag-of-words: testi con parole simili hanno coseno alto.

    Serve per provare davvero la ricerca semantica nei test, senza modello e senza
    valori casuali (stesso input -> stesso vettore).
    """
    vector = [0.0] * dim
    for word in re.findall(r"[0-9a-z]+", text.lower()):
        index = sum(ord(c) for c in word) % dim
        vector[index] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


EMBEDDING_DIM = 16


def fake_llama_transport(loaded_model: str = LOADED_MODEL_PATH) -> httpx.MockTransport:
    """Riproduce il comportamento reale di llama-server sulla Jetson."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        host = request.url.host

        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})

        if path == "/v1/models":
            model = EMBED_MODEL_PATH if host == "fake-memory" else loaded_model
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": [{"id": model, "object": "model", "owned_by": "llamacpp"}],
                    "models": [{"model": model}],
                },
            )

        if path == "/embedding":
            payload = json.loads(request.content.decode("utf-8")) if request.content else {}
            inputs = payload.get("input") or payload.get("texts") or []
            if isinstance(inputs, str):
                inputs = [inputs]
            vectors = [{"index": index, "embedding": fake_vector(text)}
                       for index, text in enumerate(inputs)]
            return httpx.Response(200, json=vectors)

        if path == "/v1/chat/completions" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            content = body["messages"][-1]["content"]
            if isinstance(content, list):
                # contenuto multimodale (Vision/OCR): testo + image_url data URL
                texts = [part.get("text", "") for part in content if part.get("type") == "text"]
                images = [part for part in content if part.get("type") == "image_url"]
                prompt = " ".join(texts)
                url = images[0]["image_url"]["url"] if images else ""
                image_note = (
                    f" [immagine {len(images)}: {url.split(';base64,')[0]} "
                    f"{len(url) - len(url.split(';base64,')[0]) - 8} byte b64]"
                    if images
                    else " [multimodale SENZA immagine]"
                )
            else:
                prompt = content
                image_note = ""
            served = loaded_model if host != "fake-memory" else EMBED_MODEL_PATH
            has_tools = bool(body.get("tools"))
            message: dict[str, object] = {"role": "assistant"}
            if has_tools:
                # comportamento reale osservato: nessun tool_calls strutturato
                message["content"] = ""
                message["reasoning_content"] = "vorrei usare get_weather"
            else:
                message["content"] = (
                    f"risposta di {loaded_model.split('/')[-1]} a: {prompt[:40]}{image_note}"
                )
            return httpx.Response(
                200,
                json={
                    "object": "chat.completion",
                    "model": served,
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 25},
                },
            )

        return httpx.Response(404, json={"error": {"message": "not found"}})

    return httpx.MockTransport(handler)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(tmp_path)


@pytest.fixture
def transport() -> httpx.MockTransport:
    return fake_llama_transport()
