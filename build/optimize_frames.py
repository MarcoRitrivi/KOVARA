#!/usr/bin/env python3
"""Ottimizza i keyframe generati dall'esperto `image` prima del montaggio.

Leggi gli ORIGINALI intatti da `build/raw-src/<clip>/` (recuperati dal nodo Core)
e scrive le versioni lavorate in `build/raw/<clip>/`. Il processo e' quindi
ripetibile: rilanciandolo il risultato non si somma due volte.

Cosa fa, in ordine:
 1. MISURA: luminanza media e mediana, p5/p95, quota di neri chiusi (<= 6/255)
    e di bianchi bruciati (>= 250/255), differenza media dal frame precedente
    (se e' alta la dissolvenza sara' piu' visibile);
 2. CORREGGE solo se serve: se la mediana e' sotto la soglia alza il gamma fin
   che' entra nel range (i frame di SD1.5 di notte tendono a chiudere);
 3. COMPATTA: 256 colori + PNG compresso, e riporta i byte risparmiati;
 4. PRODURRE `build/qc/qc-<nome>.png`: copia schiarita e ingrandita, che serve
    all'esperto visione/web per leggere il soggetto di un frame scuro.

    python3 build/optimize_frames.py                 # tutte le clip
    python3 build/optimize_frames.py --dirs memoria  # una cartella
    python3 build/optimize_frames.py --check         # misura e basta
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "build" / "raw-src"
OUT = ROOT / "build" / "raw"
QC = ROOT / "build" / "qc"

CARTELLE = ("memoria", "tavolo", "board")
MEDIANA_MIN = 42.0
MEDIANA_MAX = 100.0
# Lift di gamma (2026-11-28, misurato su build/qc/confronto-luminosita-board.png):
# moltiplicare la luminanza per 1,5 (ImageEnhance.Brightness) alza poco i neri e
# brucia le fonti di luce: b1 mediana 21 -> 31, b3 13 -> 19, b4 25 -> 37, tutte
# ancora sotto la soglia, con la lampada gia' bianca. Lo stesso target si ottiene
# con la curva di gamma: b1 21 -> 43 (g 0,70), b3 13 -> 31 (g 0,70) / 49 (g 0,55),
# b4 25 -> 48 (g 0,70), e le altezze restano sotto 255.
GAMMA_MIN = 0.55
GAMMA_MAX = 1.80
NERI_MAX = 0.14
BRUCIATI_MAX = 0.06
LATO_MIN = 512


def stats(img: Image.Image) -> dict:
    """Statistiche di luminanza dall'istogramma (256 valori), senza scorrere i pixel."""
    hist = img.convert("L").histogram()
    n = sum(hist)
    mean = sum(v * hist[v] for v in range(256)) / n
    half, mediana, acc = n // 2, 0, 0
    for v in range(256):
        acc += hist[v]
        if mediana == 0 and acc > half:
            mediana = v
    acc, p5, p95 = 0, 0, 0
    for v in range(256):
        acc += hist[v]
        if acc < n * 0.05:
            p5 = v
        if p95 == 0 and acc >= n * 0.95:
            p95 = v
    neri = sum(hist[v] for v in range(7)) / n
    bruciati = sum(hist[v] for v in range(250, 256)) / n
    dev = (sum((v - mean) ** 2 * hist[v] for v in range(256)) / n) ** 0.5
    return dict(mean=round(mean, 1), mediana=mediana, p5=p5, p95=p95,
                neri=round(neri, 3), bruciati=round(bruciati, 3), dev=round(dev, 1))


def lift_gamma(img: Image.Image, g: float) -> Image.Image:
    """Curva di gamma: g < 1 apre gli ombri senza moltiplicare le alte luci."""
    lut = [min(255, round(255 * ((v / 255.0) ** g))) for v in range(256)]
    return img.point(lut * 3)


def fix_gamma(img: Image.Image, mediana: float,
              method: str = "linear") -> tuple[Image.Image, float]:
    """Porta la mediana nel range: schiarisce se troppo scuro, scherma se troppo alto.

    method='linear' moltiplica la luminanza (comportamento storico delle clip gia' in
    pagina); method='gamma' usa la curva di gamma e cerca l'esponente meno invasivo.
    """
    if method == "gamma":
        for gg10 in range(95, int(GAMMA_MIN * 100) - 1, -5):
            gg = gg10 / 100
            cand = lift_gamma(img, gg)
            if stats(cand)["mediana"] >= MEDIANA_MIN:
                return cand, gg
        return lift_gamma(img, GAMMA_MIN), GAMMA_MIN
    if mediana < MEDIANA_MIN:
        for g10 in range(11, 25):
            g = g10 / 10
            cand = ImageEnhance.Brightness(img).enhance(g ** 0.6)
            if stats(cand)["mediana"] >= MEDIANA_MIN:
                return cand, g
        return ImageEnhance.Brightness(img).enhance(1.5), 1.5
    for g10 in range(9, 0, -1):
        g = g10 / 10
        cand = ImageEnhance.Brightness(img).enhance(g)
        if stats(cand)["mediana"] <= MEDIANA_MAX:
            return cand, g
    return ImageEnhance.Brightness(img).enhance(0.7), 0.7


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dirs", default=",".join(CARTELLE))
    ap.add_argument("--check", action="store_true", help="misura senza scrivere")
    ap.add_argument("--lift", choices=("linear", "gamma"), default="linear",
                    help="correzione luminosita': linear (default, clip gia' in pagina) o gamma")
    ns = ap.parse_args()
    QC.mkdir(parents=True, exist_ok=True)

    for d in ns.dirs.split(","):
        src_dir, out_dir = SRC / d, OUT / d
        if not src_dir.is_dir():
            print(f"[{d}] originali assenti: {src_dir}")
            continue
        out_dir.mkdir(parents=True, exist_ok=True)
        files = sorted(src_dir.glob("*.png"))
        print(f"[{d}] {len(files)} keyframe (originali -> {out_dir.relative_to(ROOT)})")
        prev = None
        tot_orig = tot_new = 0
        for f in files:
            img = Image.open(f).convert("RGB")
            s = stats(img)
            tot_orig += f.stat().st_size
            problems = []
            if min(img.size) < LATO_MIN:
                problems.append(f"lato {min(img.size)} < {LATO_MIN}")
            if s["mediana"] < MEDIANA_MIN:
                problems.append(f"mediana {s['mediana']} < {MEDIANA_MIN}")
            if s["mediana"] > MEDIANA_MAX:
                problems.append(f"mediana {s['mediana']} > {MEDIANA_MAX}")
            if s["neri"] > NERI_MAX:
                problems.append(f"neri {s['neri']:.1%} > {NERI_MAX:.0%}")
            if s["bruciati"] > BRUCIATI_MAX:
                problems.append(f"bruciati {s['bruciati']:.1%} > {BRUCIATI_MAX:.0%}")

            delta = "-"
            if prev is not None:
                dh = ImageChops.difference(prev.convert("L"), img.convert("L")).histogram()
                t = sum(dh)
                delta = round(sum(v * dh[v] for v in range(256)) / t, 1) if t else "-"

            line = (f"  {f.name:26s} {img.size[0]}x{img.size[1]} media {s['mean']:5} "
                    f"mediana {s['mediana']:4} p5 {s['p5']:3} p95 {s['p95']:4} "
                    f"neri {s['neri']:5.1%} bruciati {s['bruciati']:5.1%} "
                    f"delta {str(delta):>5} {f.stat().st_size} byte")

            if ns.check:
                print(line + "  [" + ("; ".join(problems) or "nessun problema") + "]")
                prev = img
                continue

            out, gamma = (img, 1.0)
            if s["mediana"] < MEDIANA_MIN or s["mediana"] > MEDIANA_MAX:
                out, gamma = fix_gamma(img, s["mediana"], ns.lift)
                etichetta = f"gamma {gamma:.2f}" if ns.lift == "gamma" else f"luminosita x{gamma}"
                line += (f"  -> {etichetta} "
                         f"(mediana {s['mediana']} -> {stats(out)['mediana']})")
            dst = out_dir / f.name
            out.quantize(colors=256, method=Image.MEDIANCUT).convert("RGB").save(
                dst, compress_level=6)
            tot_new += dst.stat().st_size
            print(line + f"  -> {dst.stat().st_size} byte ({100 - round(100 * dst.stat().st_size / f.stat().st_size)}% in meno)")
            if problems:
                print(f"     corretto: {'; '.join(problems)}")
            qc = QC / f"qc-{f.stem}.png"
            ImageEnhance.Brightness(out).enhance(1.6).resize(
                (out.size[0] + out.size[0] // 2, out.size[1] + out.size[1] // 2),
                Image.LANCZOS).save(qc, compress_level=3)
            prev = out
        if not ns.check and tot_orig:
            print(f"  totale {tot_orig} byte -> {tot_new} byte "
                  f"({100 - round(100 * tot_new / tot_orig)}% in meno)")


if __name__ == "__main__":
    main()
