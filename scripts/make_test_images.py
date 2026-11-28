#!/usr/bin/env python3
"""Genera immagini di test deterministiche per Vision e OCR (senza dipendenze esterne).

Due immagini:
- forme.png : sfondo bianco, cerchio rosso, quadrato blu, barra verde  -> test Vision
- testo.png : scritta "KOVARA 42" in nero su bianco (font bitmap 5x7 scalato) -> test OCR

Scritte in data/testimg/ (cartella gitignored). Nessuna libreria esterna: PNG costruito
con zlib + struct, quindi eseguibile con il solo .venv del progetto.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "testimg"

# Font bitmap 5x7 (righe come bit, bit alto = sx) limitato ai glifi serviti dal test.
FONT: dict[str, tuple[int, ...]] = {
    "K": (0b10001, 0b10010, 0b10100, 0b11000, 0b10100, 0b10010, 0b10001),
    "O": (0b01110, 0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01110),
    "V": (0b10001, 0b10001, 0b10001, 0b10001, 0b10001, 0b01010, 0b00100),
    "A": (0b00100, 0b01010, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001),
    "R": (0b11110, 0b10001, 0b10001, 0b11110, 0b10100, 0b10010, 0b10001),
    "4": (0b00010, 0b00110, 0b01010, 0b10010, 0b11111, 0b00010, 0b00010),
    "2": (0b01110, 0b10001, 0b00001, 0b00010, 0b00100, 0b01000, 0b11111),
    " ": (0, 0, 0, 0, 0, 0, 0),
}


def png_from_pixels(width: int, height: int, pixels: list[tuple[int, int, int]]) -> bytes:
    """Costruisce un PNG RGB 8-bit (senza filtri complessi: filtro 0 per riga)."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filtro None
        for x in range(width):
            r, g, b = pixels[y * width + x]
            raw += bytes((r, g, b))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


def draw_shapes(width: int = 320, height: int = 240) -> list[tuple[int, int, int]]:
    pixels = [(255, 255, 255)] * (width * height)

    # cerchio rosso: centro (80, 80), raggio 45
    cx, cy, r = 80, 80, 45
    for y in range(cy - r, cy + r + 1):
        for x in range(cx - r, cx + r + 1):
            if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                pixels[y * width + x] = (220, 30, 30)

    # quadrato blu: 200..280 x 150..220
    for y in range(150, 221):
        for x in range(200, 281):
            pixels[y * width + x] = (30, 60, 220)

    # barra verde: 20..120 x 210..225
    for y in range(210, 226):
        for x in range(20, 121):
            pixels[y * width + x] = (30, 180, 60)

    return pixels


def draw_text(text: str = "KOVARA 42", scale: int = 10, margin: int = 20) -> tuple[int, int, list[tuple[int, int, int]]]:
    glyph_w, glyph_h = 5, 7
    width = margin * 2 + len(text) * (glyph_w + 1) * scale
    height = margin * 2 + glyph_h * scale
    pixels = [(255, 255, 255)] * (width * height)

    pen_x = margin
    for ch in text.upper():
        rows = FONT.get(ch, FONT[" "])
        for gy, row_bits in enumerate(rows):
            for gx in range(glyph_w):
                if row_bits & (1 << (glyph_w - 1 - gx)):
                    for dy in range(scale):
                        for dx in range(scale):
                            px = pen_x + gx * scale + dx
                            py = margin + gy * scale + dy
                            if 0 <= px < width and 0 <= py < height:
                                pixels[py * width + px] = (10, 10, 10)
        pen_x += (glyph_w + 1) * scale

    return width, height, pixels


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    shapes = OUT_DIR / "forme.png"
    shapes.write_bytes(png_from_pixels(320, 240, draw_shapes()))
    print(f"scritta {shapes} ({shapes.stat().st_size} byte) - cerchio rosso, quadrato blu, barra verde")

    w, h, pix = draw_text()
    testo = OUT_DIR / "testo.png"
    testo.write_bytes(png_from_pixels(w, h, pix))
    print(f"scritta {testo} ({testo.stat().st_size} byte, {w}x{h}) - testo 'KOVARA 42'")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
