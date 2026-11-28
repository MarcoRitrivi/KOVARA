#!/usr/bin/env python3
"""Misura quanto le immagini della pagina vengono renderizzate rispetto alla loro dimensione nativa.

Serve a rispondere a una domanda precisa: se il CSS fissa `width: 100%` e il markup
ha anche l'attributo `height=`, l'immagine viene schiacciata o stretched? Il browser
dovrebbe usare il rapporto nativo, ma qui si misura invece di supporre.

    python3 build/misura_img.py                # 1112 e 500 px
    python3 build/misura_img.py --widths 1280  # una larghezza

Output: tabella src / box renderizzato / dimensione nativa / scarto di rapporto in %.
`scarto` = (rapporto renderizzato / rapporto nativo - 1) * 100: 0% = nessuna deformazione.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SITE = Path("/home/marco/KOVARA-site")
BROWSER = next((p for p in ("/usr/bin/chromium-browser", "/snap/bin/chromium", "chromium")
                if __import__("shutil").which(p)), None)

PROBE = """
<script>
window.addEventListener("load", function () {
  var rows = [];
  document.querySelectorAll("img").forEach(function (im) {
    var r = im.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    var nw = im.naturalWidth, nh = im.naturalHeight;
    var rr = r.width / r.height;
    var nr = nh ? nw / nh : 0;
    rows.push({
      src: (im.getAttribute("src") || "").split("/").pop(),
      cls: im.className,
      box: [Math.round(r.width), Math.round(r.height)],
      nat: [nw, nh],
      scarto: nr ? Math.round(100 * (rr / nr - 1)) : null
    });
  });
  var d = document.createElement("div");
  d.id = "img-result";
  d.textContent = JSON.stringify(rows);
  document.body.appendChild(d);
});
</script>
"""


def temp_page() -> Path:
    base = Path.home() / "test"
    d = Path(tempfile.mkdtemp(prefix="kovara-img-", dir=base))
    for name in ("assets",):
        (d / name).symlink_to(SITE / name)
    html = (SITE / "index.html").read_text(encoding="utf-8")
    html = html.replace("</head>", "<style>.beam{animation:none!important}</style>\n</head>")
    html = html.replace("</body>", PROBE + "\n</body>")
    (d / "index.html").write_text(html, encoding="utf-8")
    return d


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--widths", default="1112,500")
    ns = ap.parse_args()
    if not BROWSER:
        print("chromium non trovato")
        return 2
    page = temp_page()
    try:
        for w in (int(x) for x in ns.widths.split(",")):
            url = f"file://{page}/index.html?static=1"
            cmd = [BROWSER, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                   f"--window-size={w},1200", "--virtual-time-budget=25000", "--dump-dom", url]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=220)
            m = re.search(r'id="img-result">(.*?)</div>', r.stdout, re.DOTALL)
            if not m:
                print(f"{w}px: nessuna misura ({len(r.stdout)} byte di DOM)")
                continue
            rows = json.loads(m.group(1))
            print(f"\n=== {w}px : {len(rows)} immagini ===")
            print(f"{'file':34s} {'box':>12s} {'nativo':>12s} {'scarto':>7s}")
            for row in rows:
                sc = "-" if row["scarto"] is None else f"{row['scarto']}%"
                print(f"{row['src']:34s} {row['box'][0]:>5}x{row['box'][1]:<6} "
                      f"{row['nat'][0]:>5}x{row['nat'][1]:<6} {sc:>7s}")
    finally:
        import shutil
        shutil.rmtree(page, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
