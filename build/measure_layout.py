#!/usr/bin/env python3
"""Misura l'overflow orizzontale della pagina con Chromium headless.

Non guarda screenshot: legge il DOM dopo il layout e cerca gli elementi che
finiscono fuori dalla viewport (getBoundingClientRect().right > larghezza),
escludendo quelli dentro un antenato con overflow nascosto (caso previsto) e
segnalando a parte i blocchi che scorrono di proposito.

Nota: Chromium headless new non accetta finestre sotto i 500 px, quindi la
misura piu' stretta disponibile e' 500 px; sotto quella soglia la larghezza
utile si calcola a mano (vedi docs/MEASURED.md).

Crea una copia temporanea di index.html con lo script di misura innestato e le
risorse collegate in symlink. La copia sta in una cartella NON nascosta sotto
$HOME perche' la confezione snap di Chromium non legge le cartelle con il punto.

    python3 build/measure_layout.py
    python3 build/measure_layout.py --widths 500,1280 --lang en
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BROWSER = next((p for p in ("/usr/bin/chromium-browser", "/snap/bin/chromium", "chromium")
                if shutil.which(p)), None)

BLANK = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"

MEASURE = """
<script>
window.addEventListener("load", function () {
  var w = window.innerWidth;
  var out = { w: w, doc: document.documentElement.scrollWidth, outside: [], scrollable: [] };
  function hiddenAncestor(e) {
    for (var p = e.parentElement; p && p !== document.documentElement; p = p.parentElement) {
      var ov = getComputedStyle(p).overflowX;
      if (ov === "hidden" || ov === "clip") return true;
    }
    return false;
  }
  document.querySelectorAll("body *").forEach(function (e) {
    var r = e.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    if (getComputedStyle(e).display === "none") return;
    if (r.right > w + 1 && !hiddenAncestor(e)) {
      out.outside.push({ tag: e.tagName.toLowerCase(), cls: e.className || "-",
                         right: Math.round(r.right) });
    }
    if (e.tagName === "PRE" && e.scrollWidth > e.clientWidth + 1) {
      out.scrollable.push({ cls: e.className || "pre", sw: e.scrollWidth, cw: e.clientWidth });
    }
  });
  var box = document.createElement("div");
  box.id = "measure-result";
  box.textContent = JSON.stringify(out);
  document.body.appendChild(box);
});
</script>
"""


def temp_page() -> Path:
    base = Path.home() / "test"
    base.mkdir(parents=True, exist_ok=True)
    d = Path(tempfile.mkdtemp(prefix="kovara-measure-", dir=base))
    for name in ("assets", "docs", "build"):
        (d / name).symlink_to(ROOT / name)
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    # Le GIF delle clip (9 MB) non cambiano il layout: hanno gia' width/height nel
    # markup. Con un pixel trasparente la pagina carica in un istante.
    html = re.sub(r'src="assets/clips/[^"]*\.gif"', f'src="{BLANK}"', html)
    html = html.replace("</head>", "<style>.beam{animation:none!important}</style>\n</head>")
    html = html.replace("</body>", MEASURE + "\n</body>")
    (d / "index.html").write_text(html, encoding="utf-8")
    return d


def measure(page: Path, width: int, lang: str) -> dict:
    url = f"file://{page}/index.html?static=1&lang={lang}"
    cmd = [BROWSER, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
           f"--window-size={width},1200", "--virtual-time-budget=12000", "--dump-dom", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=150)
    m = re.search(r'id="measure-result">(.*?)</div>', r.stdout, re.DOTALL)
    if not m:
        raise RuntimeError(f"nessun risultato ({len(r.stdout)} byte di DOM) — "
                          f"{r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'nessun errore'}")
    return json.loads(m.group(1))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--widths", default="500,768,1024,1280")
    ap.add_argument("--lang", default="it", choices=("it", "en"))
    args = ap.parse_args()

    if not BROWSER:
        print("chromium non trovato: misura non eseguibile")
        return 2

    page = temp_page()
    bad = 0
    try:
        for w in (int(x) for x in args.widths.split(",")):
            t0 = time.time()
            try:
                res = measure(page, w, args.lang)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                print(f"{w:>5}px : misura non riuscita — {e}")
                bad += 1
                continue
            out, scr = res["outside"], res["scrollable"]
            print(f"{w:>5}px : {'OK' if not out else 'FUORI'}  fuori viewport {len(out)},"
                  f" pre scorrevoli {len(scr)}, documento {res['doc']}px,"
                  f" innerWidth {res['w']}  ({time.time() - t0:.0f}s)")
            for o in out[:8]:
                print(f"          {o['tag']}.{o['cls']} arriva a {o['right']}px")
            for s in scr[:8]:
                print(f"          scroll   {s['cls']}  {s['sw']} > {s['cw']}")
            bad += 1 if out else 0
    finally:
        shutil.rmtree(page, ignore_errors=True)

    print("esito           : " + ("nessun elemento fuori dalla viewport" if bad == 0
                                 else f"{bad} larghezze con elementi fuori"))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
