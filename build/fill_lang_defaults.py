#!/usr/bin/env python3
"""Riempie il contenuto dei tag bilingui vuoti con il valore di data-it.

La pagina carica i testi dagli attributi data-it / data-en e li inserisce nel
DOM con assets/js/site.js. Se il JavaScript non gira (crawler, anteprime,
accessibilita', stampa) i tag restano vuoti: questa script rende il markup
autosufficiente in italiano, senza toccare i tag che hanno gia' contenuto.

    python3 build/fill_lang_defaults.py            # applica
    python3 build/fill_lang_defaults.py --check    # solo conteggio, nessuna scrittura
    python3 build/fill_lang_defaults.py --restore  # torna ai tag vuoti (IT negli attributi)

Il valore viene copiato verbatim: le entita' (&quot; &nbsp; &lt;) restano identiche,
quindi il rendering con JS non cambia.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = ROOT / "index.html"

# tag di apertura con data-it e data-en, seguito subito dal tag di chiusura
# (nessun contenuto): niente attraversamenti tra tag perche' la chiusura e'
# ancorata all'apertura con backreference sul nome.
OPEN_CLOSE = re.compile(
    r"<([a-z][a-z0-9-]*)((?:\s[^<>]*?))>\s*</\1>",
    re.IGNORECASE,
)
ATTR_IT = re.compile(r'data-it="([^"]*)"')
ATTR_EN = re.compile(r'data-en="([^"]*)"')


def fill(html: str) -> tuple[str, int]:
    filled = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal filled
        tag, attrs = m.group(1), m.group(2)
        it, en = ATTR_IT.search(attrs), ATTR_EN.search(attrs)
        if not it or not en:
            return m.group(0)
        if not it.group(1).strip():
            return m.group(0)
        filled += 1
        return f"<{tag}{attrs}>{it.group(1)}</{tag}>"

    return OPEN_CLOSE.sub(repl, html), filled


def restore(html: str) -> tuple[str, int]:
    """Toglie il contenuto quando coincide con data-it (markup 'vuoto')."""
    emptied = 0
    pair = re.compile(
        r"<([a-z][a-z0-9-]*)((?:\s[^<>]*?))>(.*?)</\1>", re.IGNORECASE | re.DOTALL
    )

    def repl(m: re.Match[str]) -> str:
        nonlocal emptied
        tag, attrs, inner = m.group(1), m.group(2), m.group(3)
        it = ATTR_IT.search(attrs)
        if not it or not ATTR_EN.search(attrs):
            return m.group(0)
        if inner.strip() and inner.strip() == it.group(1).strip():
            emptied += 1
            return f"<{tag}{attrs}></{tag}>"
        return m.group(0)

    return pair.sub(repl, html), emptied


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    raw = HTML.read_text(encoding="utf-8")

    if mode == "--check":
        _, n = fill(raw)
        print(f"tag bilingui vuoti da riempire: {n}")
        return 0 if n == 0 else 1

    if mode == "--restore":
        out, n = restore(raw)
        HTML.write_text(out, encoding="utf-8")
        print(f"tag riportati vuoti: {n}")
        return 0

    out, n = fill(raw)
    if n == 0:
        print("nessun tag vuoto da riempire: markup gia' autosufficiente")
        return 0
    HTML.write_text(out, encoding="utf-8")
    print(f"tag riempiti con data-it: {n}")
    print(f"righe: {raw.count(chr(10)) + 1} -> {out.count(chr(10)) + 1}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
