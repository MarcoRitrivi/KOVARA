#!/usr/bin/env python3
"""Monta i keyframe generati dall'esperto immagine KOVARA in clip GIF animate.

Perche' questo script: KOVARA non ha un esperto video. L'esperto `image`
(stable-diffusion.cpp sd-server sulla Jetson) produce PNG fermi; il montaggio
(Ken Burns + dissolvenze) avviene qui, senza ffmpeg e senza rete: solo Pillow.

Uso:
    python3 build/make_clips.py                # tutte le clip
    python3 build/make_clips.py --only faro    # una sola clip
    python3 build/make_clips.py --preview      # solo strip dei keyframe (niente GIF)

Le clip escono in assets/clips/ con poster JPEG e striscia dei keyframe.
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "build" / "raw"
OUT = ROOT / "assets" / "clips"

# ---------------------------------------------------------------- timeline ---
# Ogni keyframe ha una traiettoria di camera (zoom + pan orizzontale + pan
# verticale) e una durata in secondi. Le consecuzioni sono dissolvenze.
#
# Perche' 256 colori e non 96 (misurato su clip-le-carte, 74 frame a 400x400):
#   96 colori 2 699 051 byte | 128 -> 2 707 358 | 192 -> 2 714 570 | 256 -> 2 719 546
#   cioe' +0,8% di peso, perche' il GIF comprime le differenze fra frame e la
#   palette incide poco. Il guadagno visivo pero' c'e': sui gradienti scuri e
#   dentro le dissolvenze i passi di banda si riducono molto
#   (confronto: build/qc/confronto-colori.png).
# Nota sul dither, verificata: in Pillow 9.0.1 `quantize(method=MEDIANCUT,
# dither=FLOYDSTEINBERG)` produce byte identici a `dither=NONE` (il parametro
# viene ignorato). L'alternativa del micro-rumore prima della quantizzazione
# funziona ma costa cara e non elimina le bande: +59% byte con ampiezza 1,
# +107% con ampiezza 2. Quindi qui il dither non c'e'.
CLIPS: dict[str, dict] = {
    "ciclista": {
        "out": "clip-uomo-bicicletta.gif",
        "fps": 9,
        "durata_s": 10.0,
        "lato": 400,
        "colori": 256,
        "dissolvenza_s": 0.55,
        "titolo": "L'uomo in bicicletta",
        "frames": [
            {"file": "bicycle/f1-strada-alberata.png", "nota": "strada alberata, ciclista lontano",
             "zoom": (1.00, 1.10), "pan": (0.00, -0.05), "pany": (0.00, 0.02), "dur": 2.2},
            {"file": "bicycle/f2-dietro.png", "nota": "ciclista visto da dietro",
             "zoom": (1.02, 1.12), "pan": (-0.04, 0.04), "pany": (0.00, -0.02), "dur": 1.9},
            {"file": "bicycle/f3-controluce.png", "nota": "ciclista controluce, sole sulla strada",
             "zoom": (1.05, 1.16), "pan": (0.03, -0.02), "pany": (-0.02, 0.01), "dur": 1.6},
            {"file": "bicycle/f4-lato.png", "nota": "silhouette di lato che pedala",
             "zoom": (1.04, 1.14), "pan": (0.08, 0.00), "pany": (-0.02, 0.02), "dur": 1.6},
            {"file": "bicycle/f5-vicino.png", "nota": "vista di lato vicina",
             "zoom": (1.06, 1.16), "pan": (-0.10, 0.02), "pany": (0.02, -0.02), "dur": 1.5},
            {"file": "bicycle/f6-strada-tramonto.png", "nota": "strada vuota al tramonto",
             "zoom": (1.12, 1.00), "pan": (0.00, 0.03), "pany": (0.00, 0.00), "dur": 1.2},
        ],
    },
    "memoria": {
        "out": "clip-le-carte.gif",
        "fps": 8,
        "durata_s": 9.2,
        "lato": 400,
        "colori": 256,
        "dissolvenza_s": 0.6,
        "titolo": "Le carte della memoria",
        "frames": [
            {"file": "memoria/m1-parete-cartee.png", "nota": "parete di schedine in archivio",
             "zoom": (1.00, 1.14), "pan": (0.00, -0.03), "pany": (0.00, 0.02), "dur": 2.0},
            {"file": "memoria/m2-carta-estratta.png", "nota": "una scheda viene estratta",
             "zoom": (1.10, 1.00), "pan": (-0.06, 0.04), "pany": (0.00, -0.02), "dur": 1.9},
            {"file": "memoria/m3-file-di-carte.png", "nota": "la scheda luminosa sul tavolo",
             "zoom": (1.05, 1.18), "pan": (0.03, -0.02), "pany": (-0.02, 0.01), "dur": 1.8},
            {"file": "memoria/m4-filo-tra-stack.png", "nota": "il filo che collega due gruppi",
             "zoom": (1.16, 1.02), "pan": (-0.04, 0.05), "pany": (0.00, 0.00), "dur": 1.7},
            {"file": "memoria/m5-carta-riposta.png", "nota": "la scheda torna al suo posto",
             "zoom": (1.02, 1.14), "pan": (0.00, 0.03), "pany": (0.00, 0.00), "dur": 1.8},
        ],
    },
    "tavolo": {
        "out": "clip-sei-fili.gif",
        "fps": 8,
        "durata_s": 9.4,
        "lato": 400,
        "colori": 256,
        "dissolvenza_s": 0.6,
        "titolo": "Il tavolo dei sei fili",
        "frames": [
            {"file": "tavolo/t1-lamp-sul-core.png", "nota": "il core sotto la lampada",
             "zoom": (1.00, 1.12), "pan": (0.00, -0.03), "pany": (0.00, 0.02), "dur": 2.0},
            {"file": "tavolo/t2-tre-punti-di-luce.png", "nota": "i cavi che vanno ai tool",
             "zoom": (1.04, 1.16), "pan": (-0.05, 0.04), "pany": (0.00, -0.02), "dur": 1.9},
            {"file": "tavolo/t3-sei-vetri.png", "nota": "gli esperti accesi uno per colore",
             "zoom": (1.10, 1.00), "pan": (0.04, -0.02), "pany": (-0.02, 0.02), "dur": 1.9},
            {"file": "tavolo/t4-relay.png", "nota": "il relais: il Router che sceglie",
             "zoom": (1.06, 1.18), "pan": (0.00, 0.03), "pany": (0.00, 0.00), "dur": 1.8},
            {"file": "tavolo/t5-alba-ritorno.png", "nota": "il tavolo a lavoro finito",
             "zoom": (1.14, 1.00), "pan": (-0.04, 0.00), "pany": (0.00, 0.00), "dur": 1.8},
        ],
    },
    # 2026-11-28: prima clip montata con keyframe FLUX.2 klein 4B (shim 8084),
    # non piu' SD1.5. Con 4 passi / cfg 1,0 il modello rende gia' una board
    # riconoscibile (PCB, chip, connettori) e i fili di luce restano sottili:
    # sulla stessa Jetson, SD1.5 a 4 passi non rendeva nulla di leggibile.
    "board": {
        "out": "clip-board-lavoro.gif",
        "fps": 8,
        "durata_s": 10.4,
        "lato": 400,
        "colori": 256,
        "dissolvenza_s": 0.7,
        "titolo": "La board al lavoro",
        "frames": [
            {"file": "board/b1-board-lampada.png", "nota": "la board spenta sotto la lampada",
             "zoom": (1.00, 1.14), "pan": (0.00, -0.03), "pany": (0.00, 0.02), "dur": 1.8},
            {"file": "board/b2-fili-che-escono.png", "nota": "i primi fili di luce escono dalla board",
             "zoom": (1.10, 1.00), "pan": (-0.05, 0.04), "pany": (0.00, -0.02), "dur": 1.5},
            {"file": "board/b3-sei-luci.png", "nota": "sei lampadine colorate: gli esperti accesi",
             "zoom": (1.02, 1.16), "pan": (0.04, -0.03), "pany": (-0.02, 0.01), "dur": 1.6},
            {"file": "board/b4-chip.png", "nota": "macro del chip: la scelta del Router",
             "zoom": (1.16, 1.02), "pan": (0.02, -0.02), "pany": (0.00, 0.00), "dur": 1.4},
            {"file": "board/b5-relais-e-carte.png", "nota": "i fili attraversano il tavolo fino alle schede",
             "zoom": (1.04, 1.18), "pan": (-0.06, 0.04), "pany": (0.00, -0.02), "dur": 1.5},
            {"file": "board/b6-ragnatela-topdown.png", "nota": "dall'alto: la rete e' tutta collegata",
             "zoom": (1.14, 1.00), "pan": (0.00, 0.03), "pany": (0.00, 0.00), "dur": 1.1},
            {"file": "board/b7-fine-lavoro.png", "nota": "lavoro finito, lampada spenta, ora blu",
             "zoom": (1.00, 1.12), "pan": (0.00, -0.02), "pany": (0.00, 0.02), "dur": 1.5},
        ],
    },
    "faro": {
        "out": "clip-il-faro.gif",
        "fps": 8,
        "durata_s": 11.0,
        "lato": 440,
        "colori": 256,
        "dissolvenza_s": 0.7,
        "titolo": "Il faro e le tante luci",
        "frames": [
            {"file": "lighthouse-cliff.png", "nota": "il faro al crepuscolo, la luce si accende",
             "zoom": (1.00, 1.12), "pan": (0.00, -0.04), "pany": (0.00, 0.02), "dur": 2.0},
            {"file": "lighthouse-beam.png", "nota": "il fascio nel mare",
             "zoom": (1.04, 1.16), "pan": (-0.06, 0.05), "pany": (0.00, -0.02), "dur": 1.6},
            {"file": "hero-lighthouse-wide.png", "nota": "il faro all'ora blu, il fascio verso di te",
             "zoom": (1.02, 1.14), "pan": (0.06, -0.06), "pany": (0.00, 0.02), "dur": 1.8},
            {"file": "road-light.png", "nota": "la luce arriva sulla strada (dove pedala il ciclista)",
             "zoom": (1.05, 1.18), "pan": (0.00, 0.05), "pany": (-0.03, 0.02), "dur": 1.6},
            {"file": "lamp-core.png", "nota": "dentro la lanterna: il core",
             "zoom": (1.16, 1.02), "pan": (0.02, -0.02), "pany": (0.00, 0.00), "dur": 1.6},
            {"file": "prism-rays.png", "nota": "un fascio, tante luci: gli esperti",
             "zoom": (1.02, 1.18), "pan": (-0.08, 0.06), "pany": (0.00, 0.00), "dur": 1.4},
            {"file": "boat-night.png", "nota": "le richieste arrivano alla luce",
             "zoom": (1.18, 1.00), "pan": (0.00, 0.04), "pany": (0.00, 0.00), "dur": 1.0},
        ],
    },
}


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def load(name: str) -> Image.Image:
    return Image.open(RAW / name).convert("RGB")


def ken_burns(img: Image.Image, zoom: float, pan_x: float, pan_y: float,
              out_w: int, out_h: int) -> Image.Image:
    """Ritaglia una finestra (zoom + pan) dall'immagine e la porta alla risoluzione di uscita.

    L'aspect ratio dell'uscita e' quadrato: la finestra ritagliata e' quadrata,
    quindi keyframe 768x448 e 512x512 si montano allo stesso modo.
    """
    w, h = img.size
    lato = min(w, h)
    win = int(round(lato / zoom))
    win = max(16, min(win, lato))
    cx = w / 2 + pan_x * w
    cy = h / 2 + pan_y * h
    left = int(max(0, min(w - win, cx - win / 2)))
    top = int(max(0, min(h - win, cy - win / 2)))
    return img.crop((left, top, left + win, top + win)).resize((out_w, out_h), Image.BILINEAR)


def render(img: Image.Image, key: dict, progress: float, out_w: int, out_h: int) -> Image.Image:
    p = max(0.0, min(1.0, progress))
    return ken_burns(
        img,
        lerp(key["zoom"][0], key["zoom"][1], p),
        lerp(key["pan"][0], key["pan"][1], p),
        lerp(key.get("pany", (0.0, 0.0))[0], key.get("pany", (0.0, 0.0))[1], p),
        out_w, out_h,
    )


def build(name: str, spec: dict, preview_only: bool = False) -> None:
    keys = spec["frames"]
    out_w = out_h = spec["lato"]
    fps = spec["fps"]
    cache = {k["file"]: load(k["file"]) for k in keys}

    if preview_only:
        strip_w = strip_h = 200
        strip = Image.new("RGB", (len(keys) * (strip_w + 10) - 10, strip_h + 26), (16, 18, 22))
        draw = ImageDraw.Draw(strip)
        for i, k in enumerate(keys):
            strip.paste(load(k["file"]).resize((strip_w, strip_h)), (i * (strip_w + 10), 0))
            draw.text((i * (strip_w + 10) + 2, strip_h + 4), k["nota"][:38], fill=(200, 212, 224))
        path = OUT / f"keyframe-{name}.png"
        strip.save(path, optimize=True)
        print(f"[{name}] keyframe strip -> {path}")
        return

    n_frames = int(round(spec["durata_s"] * fps))
    diss = spec["dissolvenza_s"]
    out_frames: list[Image.Image] = []

    for i in range(n_frames):
        t = i / fps
        acc = 0.0
        idx = len(keys) - 1
        for j, k in enumerate(keys):
            if t < acc + k["dur"]:
                idx = j
                break
            acc += k["dur"]
        k = keys[idx]
        local = t - acc
        cur = render(cache[k["file"]], k, local / k["dur"], out_w, out_h)

        remaining = k["dur"] - local
        if idx < len(keys) - 1 and remaining < diss:
            nxt = keys[idx + 1]
            nxt_prog = (local - (k["dur"] - diss)) / nxt["dur"]
            nxt_img = render(cache[nxt["file"]], nxt, max(0.0, nxt_prog), out_w, out_h)
            alpha = 0.18 + 0.82 * (1.0 - remaining / diss)
            cur = Image.blend(cur, nxt_img, alpha)

        out_frames.append(cur.quantize(colors=spec["colori"], method=Image.MEDIANCUT).convert("RGB"))

    OUT.mkdir(parents=True, exist_ok=True)
    gif_path = OUT / spec["out"]
    ms = int(round(1000 / fps))
    out_frames[0].save(gif_path, save_all=True, append_images=out_frames[1:], duration=ms, loop=0)

    poster = out_frames[len(out_frames) // 2]
    poster_path = OUT / (gif_path.stem + "-poster.jpg")
    poster.save(poster_path, "JPEG", quality=90, optimize=True, progressive=True)

    strip_w = strip_h = 200
    strip = Image.new("RGB", (len(keys) * (strip_w + 10) - 10, strip_h + 26), (16, 18, 22))
    draw = ImageDraw.Draw(strip)
    for i, kk in enumerate(keys):
        strip.paste(load(kk["file"]).resize((strip_w, strip_h)), (i * (strip_w + 10), 0))
        draw.text((i * (strip_w + 10) + 2, strip_h + 4), kk["nota"][:38], fill=(200, 212, 224))
    strip_path = OUT / f"keyframe-{gif_path.stem.replace('clip-', '')}.png"
    strip.save(strip_path, optimize=True)

    raw = gif_path.read_bytes()
    info = Image.open(gif_path)
    print(f"[{name}] {gif_path.name}: {info.n_frames} frame, {fps} fps, {info.info.get('duration')} ms/frame "
          f"-> {info.n_frames * info.info['duration'] / 1000:.2f} s reali, {info.size[0]}x{info.size[1]}")
    print(f"        {len(raw)} byte, sha256 {hashlib.sha256(raw).hexdigest()[:16]}")
    print(f"        poster {poster_path.name} ({poster_path.stat().st_size} byte), "
          f"strip {strip_path.name} ({strip_path.stat().st_size} byte)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="nome clip (ciclista | faro | memoria | tavolo | board)")
    ap.add_argument("--preview", action="store_true", help="solo strip keyframe, niente GIF")
    ap.add_argument("--lato", type=int, help="latenza quadrata in override (variante compatta)")
    ap.add_argument("--fps", type=int, help="fps in override")
    ap.add_argument("--colori", type=int, help="colori in override")
    ap.add_argument("--out", help="nome file output in override")
    ap.add_argument("--suffix", default="", help="suffisso del nome output, es. -web")
    ns = ap.parse_args()
    names = [ns.only] if ns.only else list(CLIPS)
    for n in names:
        if n not in CLIPS:
            raise SystemExit(f"clip {n!r} non definita ({', '.join(CLIPS)})")
        spec = dict(CLIPS[n])
        if ns.lato or ns.fps or ns.colori or ns.out:
            spec["out"] = ns.out or spec["out"].replace(".gif", f"{ns.suffix}.gif")
            if ns.lato:
                spec["lato"] = ns.lato
            if ns.fps:
                spec["fps"] = ns.fps
            if ns.colori:
                spec["colori"] = ns.colori
        build(n, spec, preview_only=ns.preview)


if __name__ == "__main__":
    main()
