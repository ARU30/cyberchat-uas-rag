from __future__ import annotations

import os

import numpy as np
import pytest

from app.models import SourceDoc, TextChunk
from app.pg import init_pg_db
from app.rag.pg_store import PostgresStore

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL untuk menjalankan tes integrasi Postgres/pgvector",
)


@pytest.fixture(scope="module")
def store() -> PostgresStore:
    import psycopg

    def drop_tables() -> None:
        with psycopg.connect(TEST_DATABASE_URL, prepare_threshold=None) as conn:
            conn.execute("DROP TABLE IF EXISTS chunks, documents, source_state, meta CASCADE")
            conn.commit()

    drop_tables()
    init_pg_db(TEST_DATABASE_URL, 4)

    instance = PostgresStore(TEST_DATABASE_URL, 4)
    yield instance
    instance.close()

    drop_tables()


def test_upsert_search_and_stats(store: PostgresStore) -> None:
    doc_a = SourceDoc(
        doc_id="doc-a",
        source="test",
        title="SQL Injection Prevention",
        url="https://example.com/a",
        content="Gunakan prepared statement.",
    )
    chunks_a = [
        TextChunk(heading="Prevention", text="Use parameterized queries for every input."),
        TextChunk(heading="Detection", text="Log and monitor suspicious SQL errors."),
    ]
    vectors_a = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]], dtype=np.float32)

    doc_b = SourceDoc(
        doc_id="doc-b",
        source="test",
        title="XSS Prevention",
        url=None,
        content="Encode output.",
    )
    chunks_b = [TextChunk(heading="Output", text="Escape untrusted HTML output.")]
    vectors_b = np.array([[0.9, 0.1, 0.0, 0.0]], dtype=np.float32)

    assert store.upsert_documents([(doc_a, chunks_a, vectors_a)]) == 2
    assert store.upsert_documents([(doc_b, chunks_b, vectors_b)]) == 1

    assert store.count_documents() == 2
    assert store.count_documents("test") == 2
    hashes = store.document_hashes("test")
    assert set(hashes) == {"doc-a", "doc-b"}

    vector_hits = store.vector_search(np.array([1.0, 0.0, 0.0, 0.0]), limit=3)
    assert vector_hits and vector_hits[0][0] == "doc-a::0"

    keyword_hits = store.bm25_search("parameterized queries", limit=3)
    assert keyword_hits and keyword_hits[0][0] == "doc-a::0"

    hybrid = store.hybrid_search("parameterized queries", np.array([1.0, 0.0, 0.0, 0.0]), limit=2)
    assert hybrid and hybrid[0].doc_id == "doc-a"

    store.set_embedding_info("test-model", 4)
    assert store.embedding_info() == {"model": "test-model", "dim": 4}
    assert store.get_meta("missing", "fallback") == "fallback"

    stats = store.stats()
    assert stats["documents"] == 2
    assert stats["chunks"] == 3
    assert stats["embedding_dim"] == 4

    assert store.delete_documents(["doc-a"]) == 2
    assert store.count_documents() == 1
    assert store.count_documents("test") == 1
