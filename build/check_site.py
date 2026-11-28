#!/usr/bin/env python3
"""Verifica del sito KOVARA: riferimenti locali, pairing IT/EN, struttura HTML.

Stampa solo fatti misurati sul file reale. Esce con codice != 0 se qualcosa non torna.
    python3 build/check_site.py
"""
from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr"}


class Checker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, int]] = []
        self.errors: list[str] = []
        self.assets: list[tuple[str, str]] = []   # (attributo, valore)
        self.lang_pairs = 0
        self.lang_only: list[str] = []

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        d = dict(attrs)
        if tag not in VOID:
            self.stack.append((tag, line))
        for key in ("src", "href"):
            val = d.get(key)
            if val:
                self.assets.append((key, val))
        has_it, has_en = "data-it" in d, "data-en" in d
        if has_it and has_en:
            self.lang_pairs += 1
        elif has_it or has_en:
            self.lang_only.append(f"{tag} riga {line} (solo data-{'it' if has_it else 'en'})")

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            self.errors.append(f"</{tag}> senza apertura (riga {self.getpos()[0]})")
            return
        top, line = self.stack[-1]
        if top == tag:
            self.stack.pop()
        else:
            self.errors.append(
                f"chiusura </{tag}> riga {self.getpos()[0]} mentre era aperto <{top}> dalla riga {line}"
            )
            # recupera: cerca l'apertura corrispondente piu' in alto
            for i in range(len(self.stack) - 1, -1, -1):
                if self.stack[i][0] == tag:
                    del self.stack[i:]
                    break


def is_local(value: str) -> bool:
    # "?lang=en" e "#anchor" sono link alla pagina corrente: nessun file da trovare
    return not re.match(r"^(https?:|mailto:|#|\?|data:)", value)


EMPTY_PAIR = re.compile(r"<([a-z][a-z0-9-]*)((?:\s[^<>]*?))>\s*</\1>", re.IGNORECASE)


class TextLen(HTMLParser):
    """Quanto testo e' gia' nel markup: cio' che si legge senza JavaScript."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.chars = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.chars += len(data.strip())


def nojs_gaps(raw: str) -> tuple[int, int]:
    """(tag bilingui senza contenuto, caratteri di testo leggibili senza JS)."""
    empty = 0
    for m in EMPTY_PAIR.finditer(raw):
        attrs = m.group(2)
        if 'data-it="' in attrs and 'data-en="' in attrs:
            empty += 1
    t = TextLen()
    t.feed(raw)
    return empty, t.chars


def main() -> int:
    html_path = ROOT / "index.html"
    raw = html_path.read_text(encoding="utf-8")
    c = Checker()
    c.feed(raw)
    c.close()

    unclosed = [f"<{t}> aperto riga {l}" for t, l in c.stack]

    print(f"file            : {html_path} ({len(raw)} byte, {raw.count(chr(10)) + 1} righe)")
    print(f"blocchi IT/EN   : {c.lang_pairs} con entrambe le lingue")
    if c.lang_only:
        print("SOLO UNA LINGUA : " + "; ".join(c.lang_only))

    missing = []
    external = []
    local_count = 0
    for attr, val in c.assets:
        if is_local(val):
            local_count += 1
            target = (ROOT / val).resolve()
            if not target.exists():
                missing.append(f"{attr}={val}")
        else:
            external.append(val)
    print(f"riferimenti     : {local_count} locali, {len(external)} esterni/ancore")
    if missing:
        print("MANCANTI        : " + ", ".join(sorted(set(missing))))

    # anche i link del README devono esistere
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    readme_missing = []
    for m in re.finditer(r"\]\(([^)#?]+)\)", readme):
        rel = m.group(1)
        if is_local(rel) and not (ROOT / rel).resolve().exists():
            readme_missing.append(rel)
    print(f"README          : {(ROOT / 'README.md').stat().st_size} byte, link mancanti: {len(readme_missing)}")
    if readme_missing:
        print("README MANCANTI : " + ", ".join(sorted(set(readme_missing))))

    empty_pairs, static_chars = nojs_gaps(raw)
    print(f"senza JS        : {static_chars} caratteri di testo nel markup, {empty_pairs} tag bilingui vuoti")
    if empty_pairs:
        print("DA RIMPIEMARE   : python3 build/fill_lang_defaults.py")

    ok = not c.errors and not unclosed and not missing and not readme_missing \
        and not c.lang_only and empty_pairs == 0
    for e in c.errors[:12]:
        print("ERRORE HTML     : " + e)
    for u in unclosed[:12]:
        print("NON CHIUSO      : " + u)

    print("esito           : " + ("OK" if ok else "DA CORREGGERE"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
