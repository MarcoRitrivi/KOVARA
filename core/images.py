"""Caricamento e validazione delle immagini per i task Vision/OCR (Fase 3).

Il Core non copia e non riscrive nessuna immagine: legge il file e costruisce il
contenuto multimodale in formato OpenAI (`image_url` con data URL base64) da
passare all'esperto.

Sicurezza applicata:
- il percorso deve risolvere dentro una cartella consentita (base_dir del progetto
  + eventuali cartelle aggiuntive dichiarate in KOVARA_IMAGE_ALLOWED_DIRS);
- nessuna lettura fuori da quelle cartelle: i percorsi relativi sono risolti
  rispetto a base_dir, i link simbolici seguiti e poi ricontrollati;
- solo formati immagine conosciuti, con magic bytes coerenti (un file `.png`
  contenente testo non viene accettato);
- dimensione massima dichiarata (default 8 MB) prima di costruire il payload.
"""

from __future__ import annotations

import base64
import binascii
from pathlib import Path
from typing import Any

# Estensioni ammesse -> MIME dichiarato al server.
ALLOWED_SUFFIXES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
}

# Magic bytes -> MIME reale del contenuto.
MAGIC_PREFIXES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"RIFF", "image/webp"),
    (b"BM", "image/bmp"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)

MAX_IMAGE_BYTES = 8 * 1024 * 1024


class ImageError(ValueError):
    """Immagine non accettata: percorso vietato, formato ignoto, file troppo grande."""


def detected_mime(data: bytes) -> str | None:
    for prefix, mime in MAGIC_PREFIXES:
        if data.startswith(prefix):
            return mime
    return None


def allowed_roots(base_dir: Path, extra_dirs: list[str] | None = None) -> list[Path]:
    roots = [Path(base_dir).resolve()]
    for item in extra_dirs or []:
        if item.strip():
            roots.append(Path(item).expanduser().resolve())
    return roots


def resolve_image_path(image_path: str, base_dir: Path,
                       extra_dirs: list[str] | None = None) -> Path:
    """Risolve il percorso e verifica che resti dentro una cartella consentita."""
    raw = Path(image_path).expanduser()
    candidate = raw if raw.is_absolute() else Path(base_dir) / raw
    resolved = candidate.resolve()

    if not resolved.exists():
        raise ImageError(f"immagine non trovata: {resolved}")
    if not resolved.is_file():
        raise ImageError(f"non e' un file: {resolved}")

    roots = allowed_roots(base_dir, extra_dirs)
    if not any(resolved == root or resolved.is_relative_to(root) for root in roots):
        raise ImageError(
            f"percorso fuori dalle cartelle consentite ({', '.join(str(r) for r in roots)}): {resolved}"
        )
    if resolved.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ImageError(f"estensione non ammessa: {resolved.suffix or 'nessuna'}")
    return resolved


def _validate_bytes(data: bytes, label: str, max_bytes: int) -> str:
    if len(data) > max_bytes:
        raise ImageError(f"{label}: {len(data)} byte superano il limite di {max_bytes} byte")
    mime = detected_mime(data)
    if mime is None:
        raise ImageError(f"{label}: contenuto non riconosciuto come immagine")
    return mime


def load_image_file(path: Path, max_bytes: int = MAX_IMAGE_BYTES) -> tuple[bytes, str]:
    size = path.stat().st_size
    if size > max_bytes:
        raise ImageError(f"{path}: {size} byte superano il limite di {max_bytes} byte")
    data = path.read_bytes()
    mime = _validate_bytes(data, str(path), max_bytes)
    expected = ALLOWED_SUFFIXES.get(path.suffix.lower())
    if expected and expected != mime:
        raise ImageError(f"{path}: estensione {path.suffix} ma contenuto {mime}")
    return data, mime


def load_image_b64(image_b64: str, max_bytes: int = MAX_IMAGE_BYTES) -> tuple[bytes, str]:
    payload = image_b64.strip()
    if payload.startswith("data:"):
        # data URL: "data:image/png;base64,...."
        _, _, rest = payload.partition(",")
        payload = rest
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageError(f"image_b64 non decodificabile: {exc}") from exc
    mime = _validate_bytes(data, "image_b64", max_bytes)
    return data, mime


def describe_image(*, image_path: str | None = None, image_b64: str | None = None,
                   base_dir: Path = Path("."), extra_dirs: list[str] | None = None,
                   max_bytes: int = MAX_IMAGE_BYTES) -> dict[str, Any]:
    """Restituisce il descrittore dell'immagine da mettere nel payload del task.

    Con `image_path` si salva SOLO il percorso assoluto: l'immagine viene letta
    all'esecuzione del task, cosi' la coda in SQLite non si riempie di base64.
    Con `image_b64` il contenuto va nel payload perche' non esiste un file comune.
    """
    if image_path and image_b64:
        raise ImageError("specificare image_path oppure image_b64, non entrambi")
    if image_path:
        resolved = resolve_image_path(image_path, base_dir, extra_dirs)
        _, mime = load_image_file(resolved, max_bytes)
        return {"path": str(resolved), "mime": mime, "bytes": resolved.stat().st_size}
    if image_b64:
        data, mime = load_image_b64(image_b64, max_bytes)
        return {"b64": base64.b64encode(data).decode("ascii"), "mime": mime, "bytes": len(data)}
    raise ImageError("nessuna immagine indicata")


def read_image_b64(descriptor: dict[str, Any], max_bytes: int = MAX_IMAGE_BYTES) -> tuple[str, str]:
    """Dal descrittore del payload alla coppia (base64, mime) pronta per il server."""
    if descriptor.get("b64"):
        return str(descriptor["b64"]), str(descriptor.get("mime") or "image/png")
    path = descriptor.get("path")
    if not path:
        raise ImageError("descrittore immagine senza path ne' b64")
    data, mime = load_image_file(Path(path), max_bytes)
    return base64.b64encode(data).decode("ascii"), mime


def multimodal_content(prompt: str, image_b64: str, mime: str) -> list[dict[str, Any]]:
    """Contenuto OpenAI-compatibile: testo + image_url con data URL."""
    return [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
    ]
