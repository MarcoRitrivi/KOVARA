#!/usr/bin/env python3
"""Locandina per le anteprime social (assets/img/og-cover.jpg), generata localmente.

Nessuna rete, nessun modello chiamato: usa solo Pillow. La riga tecnica viene
ridotta di corpo finche' sta dentro l'immagine, e se non sta nemmeno al corpo
minimo lo script esce con errore invece di tagliare il testo (era il difetto
della locandina precedente: "LAN privata, zero" mozzato sul bordo).

    python3 build/make_og_cover.py            # scrive assets/img/og-cover.jpg
    python3 build/make_og_cover.py --check    # misura senza scrivere
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
BG = ROOT / "assets" / "img" / "hero-trail.jpg"
OUT = ROOT / "assets" / "img" / "og-cover.jpg"

TITLE = "KOVARA"
SUBTITLE = "Un core. Tante menti."
TECH = "GMKtec EVO-X2 Pro  +  Raspberry Pi  +  Jetson Orin Nano  +  LAN privata, zero cloud"

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def width_of(draw: ImageDraw.ImageDraw, text: str, f) -> int:
    return int(draw.textlength(text, font=f))


def fit(draw, text: str, path: str, start: int, lowest: int, limit: int) -> tuple[int, int]:
    """Corpo massimo che sta in `limit` pixel; (corpo, larghezza) o (0, larghezza)."""
    size = start
    while size >= lowest:
        f = font(path, size)
        w = width_of(draw, text, f)
        if w <= limit:
            return size, w
        size -= 1
    return 0, width_of(draw, text, font(path, lowest))


def main() -> int:
    check = "--check" in sys.argv
    if not BG.exists():
        print(f"immagine di fondo mancante: {BG}")
        return 1

    base = Image.open(BG).convert("RGB")
    w, h = base.size

    # banda scura in basso, dove va il testo
    band_top = int(h * 0.62)
    px = base.load()
    for y in range(band_top, h):
        t = (y - band_top) / max(1, h - band_top)
        shade = int(26 + 34 * t)
        for x in range(w):
            r, g, b = px[x, y]
            px[x, y] = (int(r * (1 - t * 0.85)) + shade,
                        int(g * (1 - t * 0.85)) + shade,
                        int(b * (1 - t * 0.85)) + shade + 4)

    draw = ImageDraw.Draw(base)
    margin = 28
    limit = w - 2 * margin

    title_size = 52
    sub_size = 22
    t_size, t_w = fit(draw, TECH, FONT_REG, 19, 13, limit)
    if t_size == 0:
        print(f"TESTO NON FITTABILE: la riga tecnica misura {t_w} px contro {limit} px disponibili")
        print("accorcia TECH o allarga l'immagine")
        return 1

    f_title = font(FONT_BOLD, title_size)
    f_sub = font(FONT_REG, sub_size)
    f_tech = font(FONT_REG, t_size)

    title_w = width_of(draw, TITLE, f_title)
    sub_w = width_of(draw, SUBTITLE, f_sub)
    print(f"immagine          : {w}x{h}, banda testo da y={band_top}")
    print(f"limiti            : {limit} px di larghezza utile")
    print(f"'{TITLE}'{'':<8}: {title_w} px a {title_size}pt")
    print(f"'{SUBTITLE}'{'':<20}: {sub_w} px a {sub_size}pt")
    print(f"riga tecnica      : {t_w} px a {t_size}pt (corpo scelto per farla stare)")

    y = band_top + 12
    draw.text((margin, y), TITLE, font=f_title, fill=(255, 207, 138))
    y += 62
    draw.text((margin, y), SUBTITLE, font=f_sub, fill=(231, 237, 244))
    y += 34
    draw.text((margin, y), TECH, font=f_tech, fill=(159, 176, 192))

    if check:
        print("esito           : misura presa senza scrivere file")
        return 0

    base.save(OUT, "JPEG", quality=90)
    print(f"scritto           : {OUT} ({OUT.stat().st_size} byte)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
