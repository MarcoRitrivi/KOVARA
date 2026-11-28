#!/usr/bin/env python3
"""Genera markdown per il README dal testo inglese della landing page KOVARA.

La pagina codifica le due lingue negli atributi data-it / data-en (183 coppie):
questo script legge data-en in ordine di documento e li emette come markdown,
convertendo i tag inline contenuti negli atributi (<code>, <b>, <em>, <a>) e
mappando i link relativi (docs/, assets/) sul branch pubblicato gh-pages.
Le frasi restano verbatim: nessuna riscrittura.

    python3 scripts/make_readme_from_site.py --out README.md
    python3 scripts/make_readme_from_site.py --report        # solo il censimento delle righe
    python3 scripts/make_readme_from_site.py --src /percorso/index.html --include clips

`--report` elenca gli elementi che sulla pagina NON hanno variante inglese (testo
italiano in entrambe le lingue) e gli atributi data-en che contengono italiano:
sono gli unici punti in cui il README rischia di mostrare italiano.
"""
from __future__ import annotations

import argparse
import html as html_mod
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr"}
SKIP_SECTIONS = {"clips", "fine"}
INLINE_TAGS = {"span", "code", "strong", "em", "a", "b", "i", "kbd", "small"}
BASE_URL = "https://github.com/MarcoRitrivi/KOVARA/blob/gh-pages"
# "relative" lascia docs/... come percorso del branch in cui il README sta;
# "gh-pages" punta al branch pubblicato (utile se il documento non e' su main).
LINK_MODE = "relative"

ITALIAN_WORDS = re.compile(
    r"\b(un|una|due|tre|processo|servita|autoprodotto|che|con|per|non|sono|questo|questa|"
    r"conoscenza|memoria|quale|come|quando|dove|degli|della|dello|dalla|nello|nella|"
    r"misurato|misura|scelto|scelta|decide|fa\b|fa'\s|fa’\s|senza|entro|oltre|proprio|"
    r"propria|nostro|nostra|casa|rete|locale|locali|task in corso|lingua|italiano)\b",
    re.IGNORECASE,
)


class Node:
    def __init__(self, tag: str, attrs: dict[str, str]) -> None:
        self.tag = tag
        self.attrs = attrs
        self.children: list[Node | str] = []

    def add(self, child: "Node | str") -> None:
        self.children.append(child)


class TreeParser(HTMLParser):
    """Albero elementare; tollera i tag non chiusi che l'HTML consente."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {})
        self.stack: list[Node] = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs))
        self.stack[-1].add(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].add(Node(tag, dict(attrs)))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].add(data)


def clean(text: str) -> str:
    text = html_mod.unescape(text)
    text = text.replace("\u00a0", " ").replace("\u2009", " ")
    return " ".join(text.split())


def map_href(href: str) -> str:
    href = clean(href)
    if href.startswith(("http://", "https://", "mailto:")):
        return href
    if href.startswith(("docs/", "assets/", "build/")):
        if LINK_MODE == "gh-pages":
            return f"{BASE_URL}/{href}"
        return href if href.startswith("docs/") else ""
    return href


def inline_md(node: Node) -> str:
    """Render inline di un sottoalbero, con i tag tradotti in markdown."""
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, str):
            parts.append(child)
            continue
        if child.tag == "br":
            parts.append(" ")
            continue
        forced = child.attrs.get("data-en")
        body = inline_md(child) if forced is None else fragment_md(forced)
        if not body:
            continue
        if child.tag == "code":
            parts.append(f"`{body}`")
        elif child.tag in {"strong", "b"}:
            parts.append(f"**{body}**")
        elif child.tag in {"em", "i"}:
            parts.append(f"*{body}*")
        elif child.tag == "a":
            href = child.attrs.get("href", "")
            parts.append(f"[{body}]({map_href(href)})" if href and not href.startswith("#") else body)
        else:
            parts.append(body)
    return " ".join("".join(parts).split())


def fragment_md(fragment: str) -> str:
    """Converte un frammento HTML preso da un atributo in markdown inline."""
    parser = TreeParser()
    parser.feed(fragment)
    parser.close()
    return clean(inline_md(parser.root))


def en_text(node: Node) -> str:
    forced = node.attrs.get("data-en")
    if forced is not None:
        return fragment_md(forced)
    return clean(inline_md(node))


def first_h2(section: Node) -> Node | None:
    """Primo h2 della sezione, senza entrare in sezioni annidate."""
    for child in section.children:
        if not isinstance(child, Node):
            continue
        if child.tag == "h2":
            return child
        if child.tag == "section":
            continue
        found = first_h2(child)
        if found:
            return found
    return None


def table_rows(node: Node) -> list[list[str]]:
    rows: list[list[str]] = []
    for child in walk(node, "tr"):
        cells = [en_text(c) for c in child.children
                 if isinstance(c, Node) and c.tag in {"td", "th"}]
        if cells:
            rows.append(cells)
    return rows


def walk(node: Node, tag: str):
    for child in node.children:
        if isinstance(child, Node):
            if child.tag == tag:
                yield child
            yield from walk(child, tag)


def direct(node: Node, *tags: str) -> list[Node]:
    return [c for c in node.children if isinstance(c, Node) and c.tag in tags]


class Report:
    def __init__(self) -> None:
        self.no_variant: list[str] = []
        self.en_with_italian: list[str] = []

    def check_block(self, node: Node, text: str) -> None:
        if not text:
            return
        has_variant = has_italian_descendant(node)
        if node.attrs.get("data-en") is None and not has_variant and ITALIAN_WORDS.search(text):
            self.no_variant.append(text)
        forced = node.attrs.get("data-en")
        if forced is not None and ITALIAN_WORDS.search(clean(forced)):
            self.en_with_italian.append(text)


def has_italian_descendant(node: Node) -> bool:
    for child in node.children:
        if isinstance(child, Node) and child.attrs.get("data-en") is not None:
            return True
        if isinstance(child, Node) and has_italian_descendant(child):
            return True
    return False


def render_block(node: Node, out: list[str], report: Report) -> None:
    tag = node.tag

    if tag in {"header", "nav", "footer", "script", "style", "figure", "img", "picture", "svg"}:
        return

    if tag == "section":
        sid = node.attrs.get("id") or node.attrs.get("class") or ""
        if sid in SKIP_SECTIONS:
            return
        if sid == "hero":
            for p in direct(node, "p"):
                txt = en_text(p)
                report.check_block(p, txt)
                if txt:
                    out.append(txt)
                    out.append("")
            return
        h2 = first_h2(node)
        if h2:
            title = en_text(h2)
            report.check_block(h2, title)
            out.append(f"## {title}")
            out.append("")
        for child in node.children:
            if isinstance(child, Node):
                render_block(child, out, report)
        return

    if tag in {"h3", "h4", "h5"}:
        title = en_text(node)
        report.check_block(node, title)
        out.append(f"{'#' * int(tag[1])} {title}")
        out.append("")
        return

    if tag == "p":
        txt = en_text(node)
        report.check_block(node, txt)
        if txt:
            out.append(txt)
            out.append("")
        return

    if tag in {"ul", "ol"}:
        for li in direct(node, "li"):
            txt = en_text(li)
            report.check_block(li, txt)
            if txt:
                out.append(f"- {txt}")
        out.append("")
        return

    if tag == "table":
        rows = table_rows(node)
        if rows:
            width = max(len(r) for r in rows)
            rows = [r + [""] * (width - len(r)) for r in rows]
            out.append("| " + " | ".join(rows[0]) + " |")
            out.append("|" + "|".join(["---"] * width) + "|")
            for r in rows[1:]:
                out.append("| " + " | ".join(r) + " |")
            out.append("")
        return

    if tag == "pre":
        classes = (node.attrs.get("class") or "").split()
        if "ascii-it" in classes or "it-only" in classes:
            return
        raw = "".join(c if isinstance(c, str) else inline_md(c) for c in node.children)
        raw = html_mod.unescape(raw).replace("\u00a0", " ").strip("\n")
        if raw.strip():
            out.append("```")
            out.append(raw)
            out.append("```")
            out.append("")
        return

    for child in node.children:
        if isinstance(child, Node):
            render_block(child, out, report)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", default="/home/marco/KOVARA-site/index.html")
    ap.add_argument("--out", default="")
    ap.add_argument("--include", nargs="*", default=[])
    ap.add_argument("--report", action="store_true", help="solo censimento, nessun markdown")
    ap.add_argument("--link-mode", choices=("relative", "gh-pages"), default="relative",
                    help="relative = docs/... del branch corrente; gh-pages = link al branch della Pages")
    ap.add_argument("--pytest-count", type=int, default=0,
                    help="sostituisce il conteggio pytest pubblicato sulla pagina con una misura propria")
    args = ap.parse_args()

    global LINK_MODE
    LINK_MODE = args.link_mode

    global SKIP_SECTIONS
    SKIP_SECTIONS = SKIP_SECTIONS - set(args.include)

    src = Path(args.src)
    if not src.is_file():
        print(f"ERRORE: {src} non trovato", file=sys.stderr)
        return 1

    parser = TreeParser()
    parser.feed(src.read_text(encoding="utf-8"))
    parser.close()

    out: list[str] = []
    report = Report()
    render_block(parser.root, out, report)

    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"

    if args.pytest_count:
        hits = re.findall(r"# \d+ passed", text) + re.findall(r"\b\d+ pytest tests\b", text)
        text = re.sub(r"# \d+ passed", f"# {args.pytest_count} passed", text)
        text = re.sub(r"\b\d+ pytest tests\b", f"{args.pytest_count} pytest tests", text)
        print(f"  conteggi pytest sostituiti ({len(hits)} occorrenze: {', '.join(hits)}) "
              f"con {args.pytest_count}: la pagina pubblica conserva il suo rilevamento storico")

    print("=== censimento lingua ===")
    print(f"  blocchi SENZA variante inglese (testo italiano sulla pagina): {len(report.no_variant)}")
    for t in report.no_variant:
        print(f"    - {t[:110]}")
    print(f"  data-en che contengono parole italiane: {len(report.en_with_italian)}")
    for t in report.en_with_italian:
        print(f"    - {t[:110]}")

    if args.report:
        return 0

    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)

    print("=== markdown generato ===")
    n_h2 = len(re.findall(r"^## ", text, re.M))
    n_h3 = len(re.findall(r"^### ", text, re.M))
    n_tab = len(re.findall(r"^\|", text, re.M))
    n_li = len(re.findall(r"^- ", text, re.M))
    print(f"  righe: {len(text.splitlines())}  caratteri: {len(text)}  parole: {len(text.split())}")
    print(f"  sezioni ##: {n_h2}  sottosezioni ###: {n_h3}  "
          f"righe di tabella: {n_tab}  liste: {n_li}")
    if args.out:
        print(f"  scritto: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
