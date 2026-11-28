"""Test Fase 4 — memoria ibrida: chunking, FTS5, vettori, ricerca ibrida, versionamento.

Il servizio embeddings è il transport finto di conftest (vettori deterministici
bag-of-words, dim 16): la ricerca semantica viene verificata davvero, senza Jetson.
Nessun file reale del progetto viene scritto.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from core.api import CoreRuntime, create_app
from core.db import Database
from core.memory import MemoryStore, chunk_text, cosine, detect_kind, fts_match_expression, pack_vector, unpack_vector
from core.security import generate_api_key

MARKDOWN = """# GUIDA OPERATIVA

## 6.5 KOVARA Memory

Servizio Nomic esistente: non interromperlo, non cambiare la porta 8081.

## 7. MODEL MANAGER

llama-swap gestisce lo swap dei modelli generativi sulla Jetson.
```python
def carica(modello):
    return swap(modello)
```

## 14.1 Ricerca

Strategia: Nomic + FTS5. FTS5 cerca nomi, codici e identificativi.
"""

CODE = '''
def calcola_totale(importi):
    """somma gli importi"""
    return sum(importi)


class Report:
    def stampa(self):
        print("report")
'''


# ---------------- chunking ----------------

def test_markdown_per_sezioni_con_intestazione_e_codice_integro():
    chunks = chunk_text(MARKDOWN, kind="markdown")
    assert len(chunks) >= 4
    headings = {c.heading for c in chunks}
    assert any("KOVARA Memory" in (h or "") for h in headings)
    assert any("MODEL MANAGER" in (h or "") for h in headings)
    # il recinto di codice non viene spezzato: un chunk lo contiene intero
    assert any("def carica(modello):" in c.text and "return swap(modello)" in c.text for c in chunks)
    # ogni chunk rispetta il limite (tranne i blocchi di codice atomici)
    assert all(c.chars <= 1200 or "```" in c.text for c in chunks)


def test_codice_per_def_e_class():
    chunks = chunk_text(CODE, kind="code")
    assert detect_kind(CODE) == "code"
    assert {c.heading for c in chunks} == {"calcola_totale", "Report"}
    assert any("somma gli importi" in c.text for c in chunks)


def test_plain_e_rilevazione_automatica():
    testo = "Primo paragrafo.\n\nSecondo paragrafo con una frase molto lunga " + ("x " * 900) + ".\n\nTerzo."
    assert detect_kind(testo) == "plain"
    chunks = chunk_text(testo, kind="auto")
    assert len(chunks) > 1 and all(c.heading is None for c in chunks)
    assert all(c.chars <= 1200 for c in chunks)
    assert chunk_text("   ") == []


def test_espressione_fts_sicura_e_con_prefissi():
    assert fts_match_expression("model manager jetson") == '"model"* OR "manager"* OR "jetson"*'
    # la sintassi FTS5 non puo' arrivare dal testo utente: restano solo parole quotate
    assert (
        fts_match_expression('cane"); DROP TABLE memory_chunks;--')
        == '"cane"* OR "drop"* OR "table"* OR "memory_chunks"*'
    )
    assert fts_match_expression("il della") == ""            # solo stopwords
    assert fts_match_expression("UN SOLO TERMINE") == '"solo"* OR "termine"*'
    assert fts_match_expression("cane") == '"cane"*'
    assert fts_match_expression("via") == '"via"'             # sotto i 4 caratteri: niente prefisso


def test_pack_unpack_cosine():
    vector = [0.5, -1.0, 2.0, 0.0]
    assert unpack_vector(pack_vector(vector), 4) == vector
    assert cosine(vector, vector) == pytest.approx(1.0)
    assert cosine(vector, [0.0] * 4) == 0.0
    assert cosine([1, 2], [1, 2, 3]) == 0.0


# ---------------- store ----------------

async def build_store(settings, transport, tmp_path: Path) -> tuple[MemoryStore, Database]:
    db = Database(settings.db_path)
    await db.open()
    from core.experts import ExpertClient

    client = ExpertClient(transport=transport)
    store = MemoryStore(db, client, settings)
    return store, db


async def test_indicizzazione_e_ricerca_fts_esatta(settings, transport, tmp_path):
    store, db = await build_store(settings, transport, tmp_path)
    try:
        result = await store.index_text("docs/guida.md", MARKDOWN)
        assert result["document"]["source"] == "docs/guida.md"
        assert result["document"]["version"] == 1
        assert result["chunks"] >= 4
        assert result["embedded"]["ok"] is True and result["embedded"]["dim"] == 16

        search = await store.search("Nomic porta 8081", limit=5)
        assert search["mode"] in ("hybrid", "fts_only")
        assert search["results"], "nessun risultato"
        best = search["results"][0]
        assert "8081" in best["text"]
        assert best["source"] == "docs/guida.md"
        assert best["score_fts_bm25"] is not None
        assert best["heading"] and "Memory" in best["heading"]

        stats = await store.stats()
        assert stats["documents"] == 1 and stats["chunks"] == result["chunks"]
        assert stats["vectors"] == result["chunks"]
        assert stats["vector_bytes"] > 0
    finally:
        await db.close()


async def test_versionamento_non_sovrascrive_e_dichiara_il_conflitto(settings, transport, tmp_path):
    store, db = await build_store(settings, transport, tmp_path)
    try:
        first = await store.index_text("docs/guida.md", MARKDOWN)
        cambiato = MARKDOWN.replace("non cambiare la porta 8081", "la porta e' maintenant 8081")
        second = await store.index_text("docs/guida.md", cambiato)

        assert first["document"]["id"] != second["document"]["id"]
        assert second["document"]["version"] == 2
        assert second["document"]["supersedes"] == first["document"]["id"]

        docs = await db.list_memory_documents()
        by_id = {d["id"]: d for d in docs}
        assert len(docs) == 2
        assert by_id[first["document"]["id"]]["superseded_by"] == second["document"]["id"]
        assert by_id[second["document"]["id"]]["superseded_by"] is None

        # entrambe le versioni sono ancora cercabili: il conflitto viene dichiarato
        search = await store.search("Nomic porta 8081", limit=10)
        sources = {r["source"] for r in search["results"]}
        assert "docs/guida.md" in sources
        assert any(
            conflict["source"] == "docs/guida.md" and sorted(conflict["versions"], reverse=True) == [2, 1]
            for conflict in search["conflicts"]
        ), search["conflicts"]
    finally:
        await db.close()


async def test_ricerca_ibrida_combina_bm25_e_coseno(settings, transport, tmp_path):
    """La stessa query deve poter essere valutata da entrambe le strade."""
    store, db = await build_store(settings, transport, tmp_path)
    try:
        await store.index_text("note/swap.md",
                               "llama-swap scarica e carica i modelli sulla Jetson quando serve")
        await store.index_text("note/cucina.md", "pappa di pomodoro e pane raffermo da buttare")
        await store.index_text("note/backup.md", "backup di kobara su disco esterno ogni notte")

        search = await store.search("llama-swap modelli jetson", limit=3)
        assert search["mode"] == "hybrid", search["notes"]
        top = search["results"][0]
        assert top["source"] == "note/swap.md"
        assert top["score_fts_bm25"] is not None and top["score_cosine"] is not None
        assert top["score_fused"] > 0
        # la fonte senza parole in comune resta sotto quella pertinente
        by_source = {r["source"]: r["score_fused"] for r in search["results"]}
        if "note/cucina.md" in by_source:
            assert by_source["note/cucina.md"] < by_source["note/swap.md"], by_source
    finally:
        await db.close()


async def test_senza_vettori_la_ricognizione_dichiara_fts_only(settings, transport, tmp_path):
    store, db = await build_store(settings, transport, tmp_path)
    try:
        await store.index_text("note/solo-testo.md", "il gatto dorme sul termosifone")
        await db.conn.execute("DELETE FROM memory_vectors")
        await db.conn.commit()
        search = await store.search("termosifone gatto", limit=5)
        assert search["mode"] == "fts_only"
        assert any("nessun vettore" in note for note in search["notes"])
        assert search["results"][0]["score_cosine"] is None
    finally:
        await db.close()


async def test_cancellazione_del_documento_rimuove_anche_fts(settings, transport, tmp_path):
    store, db = await build_store(settings, transport, tmp_path)
    try:
        indexed = await store.index_text("note/temporanea.md", "informazione volatile cerca_volatile")
        assert (await store.search("cerca_volatile", limit=3))["results"]
        removed = await db.delete_memory_document(indexed["document"]["id"])
        assert removed["chunks"] == indexed["chunks"]
        assert (await store.search("cerca_volatile", limit=3))["results"] == []
        cursor = await db.conn.execute("SELECT COUNT(*) AS n FROM memory_chunks WHERE doc_id=?",
                                       (indexed["document"]["id"],))
        row = await cursor.fetchone()
        await cursor.close()
        assert row["n"] == 0
        assert (await db.list_memory_vectors()) == []
    finally:
        await db.close()


# ---------------- API ----------------

@pytest.fixture
async def memory_client(settings, transport):
    settings.ensure_dirs()
    core = CoreRuntime(settings, transport=transport)
    app = create_app(settings, runtime=core)
    key = generate_api_key("kovara-memory-test", settings.keys_path)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://core"
        ) as client:
            yield client, key, core
    # la memoria e' collegata al runtime del Core
    assert core.memory is not None


async def test_memory_cerca_e_indicizza_via_api(memory_client):
    client, key, _ = memory_client
    headers = {"X-API-Key": key}

    indexed = await client.post("/memory/documents", headers=headers,
                                json={"source": "docs/guida.md", "text": MARKDOWN})
    assert indexed.status_code == 200, indexed.text
    body = indexed.json()
    assert body["document"]["kind"] == "markdown"
    assert body["embedded"]["ok"] is True

    search = await client.post(f"/memory/search?query={'llama-swap modelli generativi'}",
                               headers=headers, timeout=30)
    assert search.status_code == 200, search.text
    results = search.json()["results"]
    assert results and "llama-swap" in results[0]["text"]

    documents = (await client.get("/memory/documents", headers=headers)).json()["documents"]
    assert len(documents) == 1 and documents[0]["chunks"] == body["chunks"]

    stats = (await client.get("/memory/stats", headers=headers)).json()
    assert stats["documents"] == 1 and stats["vectors"] == body["chunks"]

    deleted = await client.delete(f"/memory/documents/{body['document']['id']}", headers=headers)
    assert deleted.status_code == 200
    assert (await client.delete("/memory/documents/inesistente", headers=headers)).status_code == 404


async def test_memory_rifiuta_fonte_o_testo_vuoto(memory_client):
    client, key, _ = memory_client
    headers = {"X-API-Key": key}
    response = await client.post("/memory/documents", headers=headers,
                                 json={"source": " ", "text": "qualcosa"})
    assert response.status_code in (400, 422)
    response = await client.post("/memory/documents", headers=headers,
                                 json={"source": "nota.md", "text": "   "})
    assert response.status_code in (400, 422)
