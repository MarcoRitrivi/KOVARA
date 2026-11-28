"""Memoria ibrida KOVARA (master plan §14): Nomic embeddings + SQLite FTS5.

Cosa fa davvero:
- **chunking adattivo**: markdown per sezioni (intestazione conservata come contesto,
  blocchi di codice non spezzati), codice per `def`/`class`, testo semplice per paragrafi;
- **indicizzazione**: i chunk finiscono in `memory_chunks`, in FTS5 (`memory_fts`) e in
  `memory_vectors` come vettori float32 prodotti da Nomic (porta 8081, SOLO `POST /embedding`);
- **ricerca ibrida**: BM25 di FTS5 (parole esatte, nomi, identificativi) + similarità del
  coseno sui vettori, fusi con Reciprocal Rank Fusion;
- **versionamento e conflitti**: un documento che viene ri-indicizzato NON sovrascrive il
  precedente; la versione vecchia resta e viene marcatata `superseded_by`. Se nella stessa
  ricerca compaiono versioni diverse della stessa fonte, il risultato lo dichiara.

Cosa NON fa (dichiarato, non inventato):
- non usa un reranker dedicato (il master plan lo rende opzionale: "non occupare inutilmente
  la RAM Jetson");
- non indica PDF e non legge file a caso: riceve testo e una fonte dichiarata;
- non apprende automaticamente dalle conversazioni (§14.6 "SUGGEST"): le proposte di
  salvataggio restano una decisione dell'operatore;
- non tocca `llama-embed.service`: nessuna azione di avvio/arresto/swap, solo la chiamata HTTP.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import struct
import time
import uuid
from dataclasses import dataclass
from typing import Any, Iterable

from .config import Settings
from .db import Database
from .experts import ExpertClient
from .logging_setup import redact_error

log = logging.getLogger("kovara.memory")

# ---- chunking ----

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_CODE_DEF_RE = re.compile(r"^(?:@[\w.]+\s*\n)?\s*(?:def|class)\s+([\w<>_]+)", re.MULTILINE)
_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ÿ_]{2,}")
_SENTENCE_RE = re.compile(r"(?<=[.!??:])\s+")

DEFAULT_MAX_CHARS = 1200
DEFAULT_OVERLAP = 150
MAX_FTS_TOKENS = 12
RRF_K = 60


@dataclass
class Chunk:
    ordinal: int
    heading: str | None
    text: str
    chars: int

    def to_dict(self) -> dict[str, Any]:
        return {"ordinal": self.ordinal, "heading": self.heading, "text": self.text, "chars": self.chars}


def detect_kind(text: str) -> str:
    """auto -> markdown | code | plain, in base a segnali reali del contenuto."""
    headings = sum(1 for line in text.splitlines() if _HEADING_RE.match(line))
    if headings >= 2:
        return "markdown"
    code_signals = len(_CODE_DEF_RE.findall(text))
    if code_signals >= 2 and headings == 0:
        return "code"
    return "plain"


def _blocks(text: str) -> list[tuple[str, bool]]:
    """Blocchi (paragrafo o codice) con flag `is_code`. I recinti non vengono spezzati."""
    blocks: list[tuple[str, bool]] = []
    lines = text.splitlines()
    buffer: list[str] = []
    fence: str | None = None

    def flush(is_code: bool) -> None:
        body = "\n".join(buffer).strip("\n")
        if body.strip():
            blocks.append((body, is_code))
        buffer.clear()

    for line in lines:
        match = _FENCE_RE.match(line)
        if fence is None and match:
            flush(False)
            fence = match.group(1)
            buffer.append(line)
        elif fence is not None:
            buffer.append(line)
            if line.strip().startswith(fence):
                flush(True)
                fence = None
        elif not line.strip():
            flush(False)
        else:
            buffer.append(line)
    flush(fence is not None)
    return blocks


def _hard_split(text: str, max_chars: int, overlap: int) -> list[str]:
    """Spezza un testo lungo su confine di frase, con sovrapposizione."""
    sentences = [s for s in _SENTENCE_RE.split(text) if s.strip()]
    pieces: list[str] = []
    current: list[str] = []
    length = 0
    for sentence in sentences:
        if length + len(sentence) + 1 > max_chars and current:
            piece = " ".join(current)
            pieces.append(piece)
            tail: list[str] = []
            tail_len = 0
            for sentence_back in reversed(current):
                if tail_len >= overlap:
                    break
                tail.insert(0, sentence_back)
                tail_len += len(sentence_back) + 1
            current = tail
            length = tail_len
        current.append(sentence)
        length += len(sentence) + 1
    if current:
        pieces.append(" ".join(current))

    # una sola frase puo' essere piu' lunga del limite: ultima protezione a finestre
    final: list[str] = []
    for piece in pieces:
        if len(piece) <= max_chars:
            final.append(piece)
            continue
        start = 0
        while start < len(piece):
            end = min(start + max_chars, len(piece))
            final.append(piece[start:end])
            if end >= len(piece):
                break
            start = max(0, end - overlap)
    return final or [text[:max_chars]]


def _split_body(body: str, max_chars: int, overlap: int) -> list[str]:
    pieces: list[str] = []
    current: list[str] = []
    length = 0
    for block, is_code in _blocks(body):
        if len(block) > max_chars:
            # un blocco troppo lungo va isolato: unirlo ad altri supererebbe il limite
            if current:
                pieces.append("\n\n".join(current))
                current = []
                length = 0
            if is_code:
                # un blocco di codice resta intero: spezzarlo significa renderlo illeggibile
                pieces.append(block)
            else:
                pieces.extend(_hard_split(block, max_chars, overlap))
            continue
        if length + len(block) + 2 > max_chars and current:
            pieces.append("\n\n".join(current))
            current = []
            length = 0
        current.append(block)
        length += len(block) + 2
    if current:
        pieces.append("\n\n".join(current))
    return pieces


def _markdown_sections(text: str) -> list[tuple[str | None, str]]:
    """Sezioni markdown: l'intestazione resta nel corpo e viene usata come contesto del chunk."""
    sections: list[tuple[str | None, str]] = []
    stack: list[str] = []
    current_lines: list[str] = []
    current_heading: str | None = None
    fence: str | None = None

    def flush() -> None:
        body = "\n".join(current_lines).strip("\n")
        if body.strip():
            sections.append((current_heading, body))
        current_lines.clear()

    for line in text.splitlines():
        match = _FENCE_RE.match(line)
        if fence is None and match:
            fence = match.group(1)
            current_lines.append(line)
            continue
        if fence is not None:
            current_lines.append(line)
            if line.strip().startswith(fence):
                fence = None
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            flush()
            level, title = len(heading.group(1)), heading.group(2)
            stack = stack[: level - 1] + [f"{'#' * level} {title}"]
            current_heading = " > ".join(stack)
            current_lines.append(line)
            continue
        current_lines.append(line)
    flush()
    return sections or [(None, text)]


def _code_sections(text: str) -> list[tuple[str | None, str]]:
    """Sezioni di codice: ogni def/class in cima al file apre una sezione."""
    lines = text.splitlines()
    starts = [0]
    for index, line in enumerate(lines):
        if index and re.match(r"^(def|class)\s+[\w<>_]+\s*(\(|:)", line):
            starts.append(index)
    starts = sorted(set(starts))
    sections: list[tuple[str | None, str]] = []
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        body = "\n".join(lines[start:end]).strip("\n")
        if not body.strip():
            continue
        heading_match = re.match(r"^(?:def|class)\s+([\w<>_]+)", body)
        sections.append((heading_match.group(1) if heading_match else None, body))
    return sections or [(None, text)]


def _plain_sections(text: str) -> list[tuple[str | None, str]]:
    return [(None, text)]


def chunk_text(text: str, kind: str = "auto", max_chars: int = DEFAULT_MAX_CHARS,
               overlap: int = DEFAULT_OVERLAP) -> list[Chunk]:
    if not text.strip():
        return []
    resolved = detect_kind(text) if kind == "auto" else kind
    if resolved == "markdown":
        sections = _markdown_sections(text)
    elif resolved == "code":
        sections = _code_sections(text)
    else:
        sections = _plain_sections(text)

    chunks: list[Chunk] = []
    for heading, body in sections:
        for piece in _split_body(body, max_chars, overlap):
            if not piece.strip():
                continue
            chunks.append(Chunk(ordinal=len(chunks), heading=heading, text=piece, chars=len(piece)))
    return chunks


# ---- ricerca ----

def fts_match_expression(query: str) -> str:
    """Costruisce un MATCH FTS5 sicuro: nessun carattere di sintassi dal testo utente.

    Le parole diventano frasi quotate; i termini lunghi accettano anche il prefisso
    ("modello"* matcha "modellare"), cosi' nomi, codici e identificativi restano cercabili.
    """
    tokens: list[str] = []
    for token in _TOKEN_RE.findall(query):
        token = token.lower()
        if token in {"il", "lo", "la", "i", "gli", "le", "un", "una", "di", "da", "su", "per",
                    "con", "che", "come", "cosa", "qual", "nella", "del", "della", "the", "and"}:
            continue
        if token not in tokens:
            tokens.append(token)
        if len(tokens) >= MAX_FTS_TOKENS:
            break
    if not tokens:
        return ""
    parts = [f'"{token}"*' if len(token) >= 4 else f'"{token}"' for token in tokens]
    return " OR ".join(parts)


def pack_vector(vector: Iterable[float]) -> bytes:
    values = [float(v) for v in vector]
    return struct.pack(f"<{len(values)}f", *values)


def unpack_vector(blob: bytes, dim: int) -> list[float]:
    return list(struct.unpack(f"<{dim}f", blob))


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class MemoryStore:
    """Indicizzazione e ricerca. Nessuna scrittura fuori dalle tabelle memory_*."""

    def __init__(self, db: Database, client: ExpertClient, settings: Settings) -> None:
        self.db = db
        self.client = client
        self.settings = settings

    # ---------------- indicizzazione ----------------

    @property
    def memory_spec(self):
        return self.settings.experts.get("memory")

    async def index_text(self, source: str, text: str, kind: str = "auto",
                         max_chars: int = DEFAULT_MAX_CHARS) -> dict[str, Any]:
        source = source.strip()
        if not source:
            raise ValueError("source obbligatoria (provenienza del documento)")
        chunks = chunk_text(text, kind=kind, max_chars=max_chars)
        if not chunks:
            raise ValueError("testo vuoto: nessun chunk da indicizzare")

        resolved_kind = detect_kind(text) if kind == "auto" else kind
        sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        previous = await self.db.latest_memory_document(source)
        version = 1 if previous is None else int(previous["version"]) + 1
        doc_id = str(uuid.uuid4())
        now = time.time()

        await self.db.insert_memory_document(
            doc_id=doc_id, source=source, kind=resolved_kind, version=version,
            sha256=sha256, chars=len(text), created_at=now,
        )
        if previous is not None:
            await self.db.mark_memory_superseded(str(previous["id"]), doc_id)

        chunk_ids = [f"{doc_id}:{index}" for index in range(len(chunks))]
        await self.db.insert_memory_chunks(
            [
                {
                    "id": chunk_ids[index], "doc_id": doc_id, "ordinal": chunk.ordinal,
                    "heading": chunk.heading, "text": chunk.text, "chars": chunk.chars,
                    "created_at": now,
                }
                for index, chunk in enumerate(chunks)
            ]
        )

        embedded: dict[str, Any] = {"ok": False, "dim": None, "error": None}
        spec = self.memory_spec
        if spec is None:
            embedded["error"] = "esperto 'memory' non configurato: indicizzazione solo testuale (FTS5)"
        else:
            try:
                vectors = await self.client.embed(spec, [chunk.text for chunk in chunks])
                rows = []
                for chunk_id, vector in zip(chunk_ids, vectors):
                    if not vector:
                        continue
                    rows.append({"chunk_id": chunk_id, "dim": len(vector), "model": spec.model_id or "nomic",
                                 "vector": pack_vector(vector), "created_at": now})
                await self.db.insert_memory_vectors(rows)
                if rows:
                    embedded = {"ok": True, "dim": rows[0]["dim"], "error": None}
                else:
                    embedded["error"] = "Nomic ha restituito vettori vuoti"
            except Exception as exc:  # noqa: BLE001
                embedded["error"] = f"embedding non riuscite: {redact_error(exc)}"
                log.warning("indicizzazione vettori fallita per %s: %s", source, redact_error(exc))

        if previous is not None:
            await self.bus_event("memory_document_superseded", source=source,
                                 old_doc=str(previous["id"]), new_doc=doc_id, version=version)

        return {
            "document": {"id": doc_id, "source": source, "kind": resolved_kind, "version": version,
                         "sha256": sha256, "chars": len(text), "created_at": now,
                         "supersedes": previous["id"] if previous else None},
            "chunks": len(chunks),
            "embedded": embedded,
        }

    async def bus_event(self, type_: str, **data: Any) -> None:
        """Evento facoltativo: la memoria non deve mai bloccare una scrittura per un bus assente."""
        bus = getattr(self, "bus", None)
        if bus is not None:
            try:
                await bus.publish(type_, None, **data)
            except Exception:  # noqa: BLE001
                log.debug("evento %s non pubblicato", type_)

    # ---------------- ricerca ----------------

    async def search(self, query: str, limit: int = 8) -> dict[str, Any]:
        limit = max(1, min(int(limit), 40))
        candidates = max(limit * 3, 12)
        notes: list[str] = []

        # 1) testuale esatto (FTS5 BM25: punteggio piu' basso = migliore)
        fts_rank: dict[str, int] = {}
        fts_score: dict[str, float] = {}
        match = fts_match_expression(query)
        if match:
            for rank, row in enumerate(await self.db.fts_memory_search(match, candidates)):
                chunk_id = str(row["chunk_id"])
                fts_rank[chunk_id] = rank
                fts_score[chunk_id] = float(row["score"])
        else:
            notes.append("nessun termine cercabile per FTS5: solo ricerca semantica")

        # 2) semantica (Nomic + coseno)
        vector_rank: dict[str, int] = {}
        vector_score: dict[str, float] = {}
        spec = self.memory_spec
        stored = await self.db.list_memory_vectors()
        if not stored:
            notes.append("nessun vettore indicizzato: ricerca solo testuale")
        elif spec is None:
            notes.append("esperto 'memory' non configurato: ricerca solo testuale")
        else:
            try:
                embeddings = await self.client.embed(spec, [query])
                query_vector = embeddings[0] if embeddings else []
                dims = {int(row["dim"]) for row in stored}
                if not query_vector:
                    notes.append("Nomic ha restituito un vettore vuoto per la query")
                elif len(query_vector) not in dims:
                    notes.append(
                        f"dimensione query {len(query_vector)} != vettori indicizzati {sorted(dims)}: "
                        "modello embeddings cambiato, vettori da ri-indicizzare"
                    )
                else:
                    scored: list[tuple[str, float]] = []
                    texts = await self.db.get_chunk_texts([str(row["chunk_id"]) for row in stored])
                    for row in stored:
                        chunk_id = str(row["chunk_id"])
                        text = texts.get(chunk_id, {}).get("text", "")
                        if not text:
                            continue
                        score = cosine(query_vector, unpack_vector(row["vector"], int(row["dim"])))
                        scored.append((chunk_id, score))
                    scored.sort(key=lambda item: item[1], reverse=True)
                    for rank, (chunk_id, score) in enumerate(scored[:candidates]):
                        vector_rank[chunk_id] = rank
                        vector_score[chunk_id] = score
            except Exception as exc:  # noqa: BLE001
                notes.append(f"servizio embeddings non raggiungibile: {redact_error(exc)}")

        # 3) fusione RRF + punteggi originali
        fused: dict[str, float] = {}
        for chunk_id in set(fts_rank) | set(vector_rank):
            score = 0.0
            if chunk_id in fts_rank:
                score += 1.0 / (RRF_K + fts_rank[chunk_id] + 1)
            if chunk_id in vector_rank:
                score += 1.0 / (RRF_K + vector_rank[chunk_id] + 1)
            fused[chunk_id] = score
        ordered = sorted(fused, key=lambda chunk_id: fused[chunk_id], reverse=True)[:limit]

        texts = await self.db.get_chunk_texts(ordered)
        results: list[dict[str, Any]] = []
        for position, chunk_id in enumerate(ordered):
            entry = texts.get(chunk_id)
            if entry is None:
                continue
            results.append({
                "rank": position + 1,
                "chunk_id": chunk_id,
                "source": entry.get("source"),
                "document_id": entry.get("doc_id"),
                "doc_version": entry.get("version"),
                "doc_created_at": entry.get("created_at"),
                "heading": entry.get("heading"),
                "ordinal": entry.get("ordinal"),
                "chars": entry.get("chars"),
                "text": entry.get("text", ""),
                "score_fused": round(fused[chunk_id], 6),
                "score_fts_bm25": round(fts_score[chunk_id], 6) if chunk_id in fts_score else None,
                "score_cosine": round(vector_score[chunk_id], 6) if chunk_id in vector_score else None,
            })

        # 4) conflitti dichiarati: stessa fonte con versioni diverse nella stessa risposta
        by_source: dict[str, set[int]] = {}
        for result in results:
            if result.get("source"):
                by_source.setdefault(str(result["source"]), set()).add(int(result.get("doc_version") or 0))
        conflicts = [
            {"source": source, "versions": sorted(versions, reverse=True),
             "nota": "versioni diverse della stessa fonte: nessuna sovrascrittura automatica"}
            for source, versions in by_source.items() if len(versions) > 1
        ]

        mode = "hybrid" if fts_rank and vector_rank else ("fts_only" if fts_rank else "vector_only" if vector_rank else "none")
        return {
            "query": query,
            "mode": mode,
            "limit": limit,
            "results": results,
            "conflicts": conflicts,
            "notes": notes,
        }

    async def stats(self) -> dict[str, Any]:
        return await self.db.memory_stats()
