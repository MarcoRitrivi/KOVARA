#!/usr/bin/env python3
"""Applica le coppie IT/EN mancanti nella landing page KOVARA.

La pagina traduce con `[data-it][data-en]` (assets/js/site.js: `el.innerHTML = ...`),
ma 23 elementi e 4 blocchi di comando avevano solo italiano: un visitatore inglese
leggeva "1 processo", "8 profili", "Accedi", "SI'", "memoria fra sessioni".

Questo script:
  - aggiunge data-it + data-en agli elementi inline (l'italiano resta visibile in IT);
  - sdoppia i 4 blocchi <pre> in una variante it-only e una en-only, perche' un
    atributo non puo' portare tre copie dello stesso blocco in modo leggibile;
  - aggiunge a assets/css/site.css le due regole che alternano it-only / en-only.

Ogni punto cercato deve esistere UNA SOLA volta: se una ricerca non e' unica il
script non scrive nulla.

    python3 scripts/patch_site_bilingual.py --check   # solo verifica, nessuna scrittura
    python3 scripts/patch_site_bilingual.py           # applica (backup in /tmp)
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SITE = Path("/home/marco/KOVARA-site")

# (ricerca, sostituzione) per gli elementi inline
PAIRS: list[tuple[str, str]] = [
    (
        '<li>:8080 <b>Servizio Strata</b> (API key, LAN)</li>',
        '<li data-it=":8080 <b>Servizio Strata</b> (API key, LAN)" '
        'data-en=":8080 <b>Strata service</b> (API key, LAN)">'
        ':8080 <b>Servizio Strata</b> (API key, LAN)</li>',
    ),
    (
        '<li>FastAPI · uvicorn · <b>1 processo</b></li>',
        '<li data-it="FastAPI · uvicorn · <b>1 processo</b>" '
        'data-en="FastAPI · uvicorn · <b>1 process">FastAPI · uvicorn · <b>1 processo</b></li>',
    ),
    (
        '<li>https://0.0.0.0:8082 (TLS autoprodotto)</li>',
        '<li data-it="https://0.0.0.0:8082 (TLS autoprodotto)" '
        'data-en="https://0.0.0.0:8082 (self-signed TLS)">'
        'https://0.0.0.0:8082 (TLS autoprodotto)</li>',
    ),
    (
        '<li>SQLite WAL (coda, eventi, memoria, serie)</li>',
        '<li data-it="SQLite WAL (coda, eventi, memoria, serie)" '
        'data-en="SQLite WAL (queue, events, memory, series)">'
        'SQLite WAL (coda, eventi, memoria, serie)</li>',
    ),
    (
        '<li>Dashboard live servita dal Core (WS)</li>',
        '<li data-it="Dashboard live servita dal Core (WS)" '
        'data-en="Live dashboard served by the Core (WS)">'
        'Dashboard live servita dal Core (WS)</li>',
    ),
    (
        '<li>:8081 llama.cpp + Nomic embed v1.5 (protetto)</li>',
        '<li data-it=":8081 llama.cpp + Nomic embed v1.5 (protetto)" '
        'data-en=":8081 llama.cpp + Nomic embed v1.5 (guarded)">'
        ':8081 llama.cpp + Nomic embed v1.5 (protetto)</li>',
    ),
    (
        '<li>https://192.168.1.16:8082/ → Accedi</li>',
        '<li data-it="https://192.168.1.16:8082/ → Accedi" '
        'data-en="https://192.168.1.16:8082/ → Sign in">'
        'https://192.168.1.16:8082/ → Accedi</li>',
    ),
    (
        '<li>WSS · auth nel primo frame</li>',
        '<li data-it="WSS · auth nel primo frame" '
        'data-en="WSS · auth in the first frame">WSS · auth nel primo frame</li>',
    ),
    (
        '<li>:8080 llama-swap v275 — 8 profili GGUF (<code>/v1/models</code>)</li>',
        '<li data-it=":8080 llama-swap v275 — 8 profili GGUF (<code>/v1/models</code>)" '
        'data-en=":8080 llama-swap v275 — 8 GGUF profiles (<code>/v1/models</code>)">'
        ':8080 llama-swap v275 — 8 profili GGUF (<code>/v1/models</code>)</li>',
    ),
    (
        '<th>strumento / tool</th>',
        '<th data-it="strumento / tool" data-en="tool">strumento / tool</th>',
    ),
    (
        '<em>4 prove su 4 · 4,34 s</em>',
        '<em data-it="4 prove su 4 · 4,34 s" data-en="4 out of 4 checks · 4.34 s">'
        '4 prove su 4 · 4,34 s</em>',
    ),
    (
        '<em>2 prove su 2</em>',
        '<em data-it="2 prove su 2" data-en="2 out of 2 checks">2 prove su 2</em>',
    ),
    (
        '<p class="mono small">:8081 · 768 dim · residente, servizio protetto</p>',
        '<p class="mono small" data-it=":8081 · 768 dim · residente, servizio protetto" '
        'data-en=":8081 · 768 dim · resident, guarded service">'
        ':8081 · 768 dim · residente, servizio protetto</p>',
    ),
    (
        '<em>hybrid · BM25 + coseno</em>',
        '<em data-it="hybrid · BM25 + coseno" data-en="hybrid · BM25 + cosine">'
        'hybrid · BM25 + coseno</em>',
    ),
    (
        '<em>71-75 s a 4 passi · 180 s a 20 passi</em>',
        '<em data-it="71-75 s a 4 passi · 180 s a 20 passi" '
        'data-en="71-75 s at 4 steps · 180 s at 20 steps">'
        '71-75 s a 4 passi · 180 s a 20 passi</em>',
    ),
    (
        '<p class="mono small">llama-swap v275 · 8 profili · ttl 600 s</p>',
        '<p class="mono small" data-it="llama-swap v275 · 8 profili · ttl 600 s" '
        'data-en="llama-swap v275 · 8 profiles · ttl 600 s">'
        'llama-swap v275 · 8 profili · ttl 600 s</p>',
    ),
    (
        '<em>4,4 s caldo · 36,4 s freddo</em>',
        '<em data-it="4,4 s caldo · 36,4 s freddo" data-en="4.4 s warm · 36.4 s cold">'
        '4,4 s caldo · 36,4 s freddo</em>',
    ),
    (
        '<td>16,1 s e 16,3 s a modello caldo; 20,5 s la prima chiamata (swap)</td>',
        '<td data-it="16,1 s e 16,3 s a modello caldo; 20,5 s la prima chiamata (swap)" '
        'data-en="16.1 s and 16.3 s with the model warm; 20.5 s on the first call (swap)">'
        '16,1 s e 16,3 s a modello caldo; 20,5 s la prima chiamata (swap)</td>',
    ),
    (
        '<td>11,6 s dichiarati dal Core</td>',
        '<td data-it="11,6 s dichiarati dal Core" data-en="11.6 s as reported by the Core">'
        '11,6 s dichiarati dal Core</td>',
    ),
    (
        '<tr><td>generare immagini</td><td class="mono ok">SI\'</td>',
        '<tr><td data-it="generare immagini" data-en="generate images">generare immagini</td>'
        '<td class="mono ok" data-it="SI\'" data-en="YES">SI\'</td>',
    ),
    (
        '<tr><td>leggere screenshot e documenti</td><td class="mono ok">SI\'</td>',
        '<tr><td data-it="leggere screenshot e documenti" '
        'data-en="read screenshots and documents">leggere screenshot e documenti</td>'
        '<td class="mono ok" data-it="SI\'" data-en="YES">SI\'</td>',
    ),
    (
        '<tr><td>memoria fra sessioni</td><td class="mono ok">SI\'</td>',
        '<tr><td data-it="memoria fra sessioni" data-en="memory across sessions">'
        'memoria fra sessioni</td>'
        '<td class="mono ok" data-it="SI\'" data-en="YES">SI\'</td>',
    ),
    (
        '<tr><td>codice e ragionamento</td><td class="mono ko">NO</td>',
        '<tr><td data-it="codice e ragionamento" data-en="code and reasoning">'
        'codice e ragionamento</td><td class="mono ko">NO</td>',
    ),
    (
        "<tr><td>velocita'</td><td class=\"mono pari\">PARI</td>",
        '<tr><td data-it="velocita\'" data-en="speed">velocita\'</td>'
        '<td class="mono pari" data-it="PARI" data-en="PARITY">PARI</td>',
    ),
    (
        '<tr><td>parallelo e throughput</td><td class="mono ko">NO</td>',
        '<tr><td data-it="parallelo e throughput" data-en="parallelism and throughput">'
        'parallelo e throughput</td><td class="mono ko">NO</td>',
    ),
]

CSS_RULES = """
/* Varianti IT/EN dei blocchi di comando: una sola visibile per lingua. */
body.lang-en .it-only { display: none; }
body.lang-it .en-only { display: none; }
"""

PRE_IT_TO_EN: list[tuple[str, str]] = [
    (
        "# certificato LAN EC P-256",
        "# LAN EC P-256 certificate",
    ),
    (
        "# llama.cpp + modelli GGUF",
        "# llama.cpp + GGUF models",
    ),
    (
        "# stable-diffusion.cpp senza CUTLASS",
        "# stable-diffusion.cpp without CUTLASS",
    ),
    (
        "# pesi FLUX.2 klein 4B + text encoder + VAE",
        "# FLUX.2 klein 4B weights + text encoder + VAE",
    ),
    (
        "# :8084, shim one-shot di sd-cli (kovara-flux-shim.service)",
        "# :8084, one-shot shim of sd-cli (kovara-flux-shim.service)",
    ),
    (
        "# -> data/generated/&lt;task&gt;-0.png  (path, bytes, sha256 nel risultato)",
        "# -> data/generated/&lt;task&gt;-0.png  (path, bytes, sha256 in the result)",
    ),
    (
        "# FLUX.2: 4 passi / cfg 1,0 = 71-75 s misurati; 20 passi / cfg 6,0 (default del Core) = 180 s",
        "# FLUX.2: 4 steps / cfg 1.0 = 71-75 s measured; 20 steps / cfg 6.0 (Core default) = 180 s",
    ),
    (
        "# misura i keyframe, corregge la luminanza, comprime",
        "# measures keyframes, fixes luminance, compresses",
    ),
    (
        "# monta tutte le clip",
        "# builds every clip",
    ),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--site", default=str(SITE))
    args = ap.parse_args()

    site = Path(args.site)
    html_path = site / "index.html"
    css_path = site / "assets" / "css" / "site.css"
    if not html_path.is_file():
        print(f"ERRORE: {html_path} non trovato", file=sys.stderr)
        return 1

    html = html_path.read_text(encoding="utf-8")
    css = css_path.read_text(encoding="utf-8")

    problems = []
    already = 0
    todo: list[tuple[str, str]] = []
    for old, new in PAIRS:
        n = html.count(old)
        if n == 0 and html.count(new) == 1:
            already += 1
        elif n != 1:
            problems.append(f"ricerca non unica ({n} occorrenze): {old[:70]}")
        else:
            todo.append((old, new))

    # localizza i blocchi <pre class="mono"> con commenti italiani
    pre_already = html.count('class="mono it-only"')
    pre_targets = []
    if pre_already == 0:
        for it_comment, en_comment in PRE_IT_TO_EN:
            n = html.count(it_comment)
            if n != 1:
                problems.append(f"commento non unico ({n}): {it_comment[:60]}")
    elif pre_already != 4:
        problems.append(f"varianti it-only trovate: {pre_already} (atteso 4 o 0)")

    if problems:
        print("ERRORE: sostituzioni non applicabili:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1

    for old, new in todo:
        html = html.replace(old, new, 1)

    # duplica i blocchi <pre class="mono"> che hanno commenti italiani:
    # prende ogni <pre class="mono"> ... </pre> e ne scrive la variante en-only
    blocks: list[tuple[str, str]] = []
    if pre_already == 0:
        start = 0
        while True:
            i = html.find('<pre class="mono">', start)
            if i < 0:
                break
            j = html.find("</pre>", i)
            if j < 0:
                break
            block = html[i:j + len("</pre>")]
            if any(c in block for c, _ in PRE_IT_TO_EN):
                en = block
                for it_comment, en_comment in PRE_IT_TO_EN:
                    en = en.replace(it_comment, en_comment)
                blocks.append((block, en))
            start = j + len("</pre>")

    if pre_already == 0 and len(blocks) != 4:
        print(f"ERRORE: blocchi di comando con commenti italiani trovati: {len(blocks)} (atteso 4)",
              file=sys.stderr)
        return 1

    for it_block, en_block in blocks:
        it_tagged = it_block.replace('<pre class="mono">', '<pre class="mono it-only">', 1)
        en_tagged = en_block.replace('<pre class="mono">', '<pre class="mono en-only">', 1)
        html = html.replace(it_block, it_tagged + "\n" + en_tagged, 1)

    print("=== applicato ===")
    print(f"  coppie data-it/data-en: {len(PAIRS)} (da applicare {len(todo)}, gia' presenti {already})")
    print(f"  blocchi di comando duplicati in it-only + en-only: {len(blocks)}")
    print(f"  commenti tradotti nella variante en: {len(PRE_IT_TO_EN)}")
    for block, en in blocks:
        print(f"    - blocco: {block.splitlines()[1][:70]}")

    new_css = css
    if "it-only" not in new_css:
        new_css = css.rstrip() + "\n" + CSS_RULES
        print(f"  regole CSS aggiunte: 2 (it-only / en-only)")
    else:
        print("  regole CSS it-only/en-only gia' presenti: nessuna aggiunta")

    if args.check:
        print("esito: verifica passata, nessun file scritto.")
        return 0

    stamp = "site-patch"
    shutil.copy2(html_path, Path("/tmp") / f"{stamp}-index.html.bak")
    shutil.copy2(css_path, Path("/tmp") / f"{stamp}-site.css.bak")
    html_path.write_text(html, encoding="utf-8")
    css_path.write_text(new_css, encoding="utf-8")
    print(f" backup: /tmp/{stamp}-index.html.bak e /tmp/{stamp}-site.css.bak")
    print(f"scritti: {html_path} ({len(html)} caratteri), {css_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
