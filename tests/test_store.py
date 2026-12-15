import hashlib
from datetime import UTC, datetime

import numpy as np

from app.db import init_db
from app.models import SourceDoc, TextChunk
from app.rag.store import Store


def _unit(*values: float) -> np.ndarray:
    vector = np.asarray(values, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def make_store(tmp_path) -> Store:
    db_path = tmp_path / "test.sqlite3"
    init_db(db_path)
    return Store(db_path)


def test_upsert_hybrid_search_and_delete(tmp_path):
    store = make_store(tmp_path)
    content = "Panduan mencegah SQL injection dengan parameterized query."
    doc = SourceDoc(
        doc_id="owasp-cs/SQL_Injection_Prevention_Cheat_Sheet",
        source="owasp-cheatsheets",
        title="SQL Injection Prevention",
        url="https://example.org/sql",
        content=content,
    )
    chunks = [
        TextChunk("Prevention", "Gunakan parameterized query untuk mencegah SQL injection."),
        TextChunk("Detection", "Pantau log untuk percobaan SQL injection."),
    ]
    vectors = np.stack([_unit(1, 0, 0, 0), _unit(0.9, 0.1, 0, 0)])

    inserted = store.upsert_documents([(doc, chunks, vectors)])
    assert inserted == 2

    stats = store.stats()
    assert stats["documents"] == 1
    assert stats["chunks"] == 2
    assert stats["sources"][0]["source"] == "owasp-cheatsheets"

    hits = store.hybrid_search("sql injection", _unit(1, 0, 0, 0), limit=2, candidates=10)
    assert hits
    assert hits[0].doc_id == doc.doc_id
    assert hits[0].url == doc.url

    keyword_hits = store.keyword_hits("injection", limit=5)
    assert keyword_hits
    assert keyword_hits[0].source == "owasp-cheatsheets"

    stored_hash = store.document_hashes("owasp-cheatsheets")[doc.doc_id]
    assert stored_hash == hashlib.sha256(content.encode("utf-8")).hexdigest()

    deleted = store.delete_documents([doc.doc_id])
    assert deleted == 2
    assert store.stats()["documents"] == 0
    assert store.stats()["chunks"] == 0
    assert store.keyword_hits("injection") == []
    assert store.vector_search(_unit(1, 0, 0, 0)) == []


def test_meta_and_sync_schedule(tmp_path):
    store = make_store(tmp_path)
    assert store.should_sync(24) is True

    store.set_meta("last_sync_at", "2026-01-01T00:00:00+00:00")
    assert store.should_sync(24) is True

    store.set_meta("last_sync_at", datetime.now(UTC).isoformat())
    assert store.should_sync(24) is False

    store.set_embedding_info("model-x", 384)
    info = store.embedding_info()
    assert info == {"model": "model-x", "dim": 384}


def test_update_replaces_old_chunks(tmp_path):
    store = make_store(tmp_path)
    doc = SourceDoc("d1", "src", "Judul", None, "konten awal")
    store.upsert_documents(
        [
            (
                doc,
                [TextChunk(None, "teks lama yang cukup panjang untuk diindeks")],
                np.stack([_unit(1, 0)]),
            )
        ]
    )

    updated_doc = SourceDoc("d1", "src", "Judul", None, "konten baru")
    store.upsert_documents(
        [
            (
                updated_doc,
                [
                    TextChunk(None, "teks baru bagian pertama yang cukup panjang"),
                    TextChunk(None, "teks baru bagian kedua yang cukup panjang"),
                ],
                np.stack([_unit(1, 0), _unit(0, 1)]),
            )
        ]
    )

    stats = store.stats()
    assert stats["documents"] == 1
    assert stats["chunks"] == 2
    assert store.keyword_hits("lama") == []
    assert len(store.keyword_hits("baru")) == 2
