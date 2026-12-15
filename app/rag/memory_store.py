from __future__ import annotations

import threading
from datetime import UTC, datetime

import numpy as np

from ..models import SearchHit, SourceDoc, TextChunk
from .ranking import HybridRanking
from .utils import fts_tokens, sha256, utcnow


class NullEmbedder:
    """Embedder ringan untuk mode serverless stateless (pencarian kata kunci + Gemini live)."""

    @property
    def is_loaded(self) -> bool:
        return False

    def encode_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, 1), dtype=np.float32)
        return np.zeros((len(texts), 1), dtype=np.float32)

    def encode_query(self, text: str) -> np.ndarray:
        raise RuntimeError("Embedding tidak aktif pada mode stateless; memakai pencarian kata kunci.")


class MemoryStore(HybridRanking):
    """Store in-memory ringan untuk Vercel tanpa Postgres eksternal."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._meta: dict[str, str] = {}
        self._documents: dict[str, dict] = {}
        self._chunks: dict[str, dict] = {}
        self._source_state: dict[str, dict] = {}

    def close(self) -> None:
        return None

    def invalidate(self) -> None:
        return None

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            return self._meta.get(key, default)

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._meta[key] = value

    def embedding_info(self) -> dict:
        dim = self.get_meta("embedding_dim")
        return {
            "model": self.get_meta("embedding_model"),
            "dim": int(dim) if dim and dim.isdigit() else 0,
        }

    def set_embedding_info(self, model: str, dim: int) -> None:
        self.set_meta("embedding_model", model)
        self.set_meta("embedding_dim", str(dim))

    def should_sync(self, interval_hours: int) -> bool:
        last = self.get_meta("last_sync_at")
        if not last:
            return True
        try:
            stamp = datetime.fromisoformat(last)
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=UTC)
            return (datetime.now(UTC) - stamp).total_seconds() >= interval_hours * 3600
        except ValueError:
            return True

    # ------------------------------------------------------------- documents
    def document_hashes(self, source: str) -> dict[str, str]:
        with self._lock:
            return {
                doc_id: doc["content_hash"]
                for doc_id, doc in self._documents.items()
                if doc["source"] == source
            }

    def list_documents(
        self, source: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict]:
        with self._lock:
            docs = [
                {
                    "doc_id": doc["doc_id"],
                    "source": doc["source"],
                    "title": doc["title"],
                    "url": doc["url"],
                    "chunk_count": doc["chunk_count"],
                    "updated_at": doc["updated_at"],
                }
                for doc in self._documents.values()
                if source is None or doc["source"] == source
            ]
        docs.sort(key=lambda d: (d["updated_at"], d["title"]), reverse=True)
        return docs[offset : offset + limit]

    def count_documents(self, source: str | None = None) -> int:
        with self._lock:
            if source is None:
                return len(self._documents)
            return sum(1 for doc in self._documents.values() if doc["source"] == source)

    def upsert_documents(
        self,
        entries: list[tuple[SourceDoc, list[TextChunk], np.ndarray]],
    ) -> int:
        if not entries:
            return 0
        stamp = utcnow()
        inserted = 0
        with self._lock:
            for doc, chunks, _vectors in entries:
                self._documents[doc.doc_id] = {
                    "doc_id": doc.doc_id,
                    "source": doc.source,
                    "title": doc.title,
                    "url": doc.url,
                    "content_hash": sha256(doc.content),
                    "chunk_count": len(chunks),
                    "updated_at": stamp,
                }
                old_ids = [
                    cid for cid, item in self._chunks.items() if item["doc_id"] == doc.doc_id
                ]
                for cid in old_ids:
                    self._chunks.pop(cid, None)
                for ordinal, chunk in enumerate(chunks):
                    cid = f"{doc.doc_id}::{ordinal}"
                    self._chunks[cid] = {
                        "chunk_id": cid,
                        "doc_id": doc.doc_id,
                        "source": doc.source,
                        "title": doc.title,
                        "url": doc.url,
                        "heading": chunk.heading,
                        "text": chunk.text,
                        "tokens": set(
                            fts_tokens(f"{doc.title} {chunk.heading or ''} {chunk.text}", limit=64)
                        ),
                    }
                    inserted += 1
        return inserted

    def delete_documents(self, doc_ids: list[str]) -> int:
        if not doc_ids:
            return 0
        targets = set(doc_ids)
        deleted = 0
        with self._lock:
            for doc_id in targets:
                self._documents.pop(doc_id, None)
            chunk_ids = [cid for cid, item in self._chunks.items() if item["doc_id"] in targets]
            for cid in chunk_ids:
                self._chunks.pop(cid, None)
                deleted += 1
        return deleted

    def record_source_state(self, source: str, error: str | None = None) -> None:
        stamp = None if error else utcnow()
        with self._lock:
            prev = self._source_state.get(source, {})
            self._source_state[source] = {
                "source": source,
                "last_sync_at": stamp or prev.get("last_sync_at"),
                "last_error": error,
            }

    # ------------------------------------------------------------- retrieval
    def vector_search(self, query_vector: np.ndarray, limit: int = 24) -> list[tuple[str, float]]:
        return []

    def bm25_search(self, query: str, limit: int = 24) -> list[tuple[str, float]]:
        q_tokens = set(fts_tokens(query))
        if not q_tokens or limit <= 0:
            return []
        scored: list[tuple[str, float]] = []
        with self._lock:
            for cid, item in self._chunks.items():
                overlap = len(q_tokens & item["tokens"])
                if overlap > 0:
                    scored.append((cid, float(overlap)))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:limit]

    def get_chunks_by_ids(self, chunk_ids: list[str]) -> list[SearchHit]:
        if not chunk_ids:
            return []
        with self._lock:
            hits = []
            for cid in chunk_ids:
                item = self._chunks.get(cid)
                if item:
                    hits.append(
                        SearchHit(
                            chunk_id=item["chunk_id"],
                            doc_id=item["doc_id"],
                            source=item["source"],
                            title=item["title"],
                            url=item["url"],
                            heading=item["heading"],
                            text=item["text"],
                        )
                    )
            return hits

    # ----------------------------------------------------------------- stats
    def stats(self) -> dict:
        with self._lock:
            by_source: dict[str, dict] = {}
            for doc in self._documents.values():
                src = doc["source"]
                entry = by_source.setdefault(
                    src,
                    {
                        "source": src,
                        "documents": 0,
                        "chunks": 0,
                        "updated_at": doc["updated_at"],
                    },
                )
                entry["documents"] += 1
                entry["chunks"] += doc["chunk_count"]
                if doc["updated_at"] > entry["updated_at"]:
                    entry["updated_at"] = doc["updated_at"]

            sources = []
            for src in sorted(by_source):
                item = dict(by_source[src])
                state = self._source_state.get(src, {})
                item["last_sync_at"] = state.get("last_sync_at") or item.get("updated_at")
                item["last_error"] = state.get("last_error")
                sources.append(item)

            doc_count = len(self._documents)
            chunk_count = len(self._chunks)

        info = self.embedding_info()
        return {
            "documents": doc_count,
            "chunks": chunk_count,
            "sources": sources,
            "last_sync_at": self.get_meta("last_sync_at"),
            "embedding_model": info["model"],
            "embedding_dim": info["dim"],
            "db_size_bytes": 0,
        }
