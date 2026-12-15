from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from ..db import connect
from ..models import SearchHit, SourceDoc, TextChunk
from .ranking import HybridRanking
from .utils import fts_tokens, sha256, utcnow


class Store(HybridRanking):
    """SQLite sebagai vector store + FTS5, dengan cache matriks di memori."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._cache_lock = threading.Lock()
        self._cache: tuple[list[str], np.ndarray] | None = None

    def _conn(self) -> sqlite3.Connection:
        return connect(self.db_path)

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._conn() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO meta(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def embedding_info(self) -> dict:
        dim = self.get_meta("embedding_dim")
        return {
            "model": self.get_meta("embedding_model"),
            "dim": int(dim) if dim and dim.isdigit() else 0,
        }

    def set_embedding_info(self, model: str, dim: int) -> None:
        self.set_meta("embedding_model", model)
        self.set_meta("embedding_dim", str(dim))
        self.invalidate()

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
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT doc_id, content_hash FROM documents WHERE source = ?", (source,)
            ).fetchall()
        return {row["doc_id"]: row["content_hash"] for row in rows}

    def list_documents(
        self, source: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict]:
        sql = (
            "SELECT doc_id, source, title, url, chunk_count, updated_at FROM documents "
            "WHERE (? IS NULL OR source = ?) ORDER BY updated_at DESC, title ASC LIMIT ? OFFSET ?"
        )
        with self._conn() as conn:
            rows = conn.execute(sql, (source, source, limit, offset)).fetchall()
        return [dict(row) for row in rows]

    def count_documents(self, source: str | None = None) -> int:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM documents WHERE (? IS NULL OR source = ?)",
                (source, source),
            ).fetchone()
        return int(row["n"])

    def upsert_documents(
        self,
        entries: list[tuple[SourceDoc, list[TextChunk], np.ndarray]],
    ) -> int:
        """Ganti seluruh chunk untuk dokumen-dokumen yang diperbarui. Return jumlah chunk."""
        if not entries:
            return 0

        stamp = utcnow()
        inserted = 0

        with self._conn() as conn:
            for doc, chunks, vectors in entries:
                if len(chunks) != len(vectors):
                    raise ValueError(f"Jumlah chunk dan vektor tidak sama untuk {doc.doc_id}")

                content_hash = sha256(doc.content)
                conn.execute(
                    """
                    INSERT INTO documents(doc_id, source, title, url, content_hash, chunk_count, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(doc_id) DO UPDATE SET
                        source = excluded.source,
                        title = excluded.title,
                        url = excluded.url,
                        content_hash = excluded.content_hash,
                        chunk_count = excluded.chunk_count,
                        updated_at = excluded.updated_at
                    """,
                    (
                        doc.doc_id,
                        doc.source,
                        doc.title,
                        doc.url,
                        content_hash,
                        len(chunks),
                        stamp,
                    ),
                )

                old_ids = [
                    row["chunk_id"]
                    for row in conn.execute(
                        "SELECT chunk_id FROM chunks WHERE doc_id = ?", (doc.doc_id,)
                    ).fetchall()
                ]
                if old_ids:
                    conn.executemany(
                        "DELETE FROM chunks_fts WHERE chunk_id = ?", [(cid,) for cid in old_ids]
                    )
                conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc.doc_id,))

                for ordinal, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
                    chunk_id = f"{doc.doc_id}::{ordinal}"
                    conn.execute(
                        """
                        INSERT INTO chunks(chunk_id, doc_id, ordinal, heading, text, embedding)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            chunk_id,
                            doc.doc_id,
                            ordinal,
                            chunk.heading,
                            chunk.text,
                            np.asarray(vector, dtype=np.float32).tobytes(),
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO chunks_fts(chunk_id, text, title, heading)
                        VALUES (?, ?, ?, ?)
                        """,
                        (chunk_id, chunk.text, doc.title, chunk.heading or ""),
                    )
                    inserted += 1

        self.invalidate()
        return inserted

    def delete_documents(self, doc_ids: list[str]) -> int:
        if not doc_ids:
            return 0
        deleted = 0
        with self._conn() as conn:
            for doc_id in doc_ids:
                ids = [
                    row["chunk_id"]
                    for row in conn.execute(
                        "SELECT chunk_id FROM chunks WHERE doc_id = ?", (doc_id,)
                    ).fetchall()
                ]
                if ids:
                    conn.executemany(
                        "DELETE FROM chunks_fts WHERE chunk_id = ?", [(cid,) for cid in ids]
                    )
                cur = conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
                deleted += cur.rowcount
                conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
        self.invalidate()
        return deleted

    def record_source_state(self, source: str, error: str | None = None) -> None:
        stamp = None if error else utcnow()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO source_state(source, last_sync_at, last_error)
                VALUES (?, ?, ?)
                ON CONFLICT(source) DO UPDATE SET
                    last_sync_at = COALESCE(excluded.last_sync_at, source_state.last_sync_at),
                    last_error = excluded.last_error
                """,
                (source, stamp, error),
            )

    # ------------------------------------------------------------- retrieval
    def invalidate(self) -> None:
        with self._cache_lock:
            self._cache = None

    def _load_cache(self) -> tuple[list[str], np.ndarray]:
        with self._cache_lock:
            if self._cache is not None:
                return self._cache
            with self._conn() as conn:
                meta_row = conn.execute(
                    "SELECT value FROM meta WHERE key = 'embedding_dim'"
                ).fetchone()
                rows = conn.execute(
                    "SELECT chunk_id, embedding FROM chunks WHERE embedding IS NOT NULL"
                ).fetchall()
            expected_dim = (
                int(meta_row["value"])
                if meta_row and meta_row["value"] and meta_row["value"].isdigit()
                else None
            )
            ids: list[str] = []
            vectors: list[np.ndarray] = []
            dim = expected_dim
            for row in rows:
                vector = np.frombuffer(row["embedding"], dtype=np.float32)
                if vector.size == 0:
                    continue
                if dim is None:
                    dim = vector.size
                if vector.size != dim:
                    continue
                ids.append(row["chunk_id"])
                vectors.append(vector)
            matrix = (
                np.vstack(vectors).astype(np.float32)
                if vectors
                else np.empty((0, 0), dtype=np.float32)
            )
            self._cache = (ids, matrix)
            return self._cache

    def vector_search(self, query_vector: np.ndarray, limit: int = 24) -> list[tuple[str, float]]:
        ids, matrix = self._load_cache()
        if not ids or matrix.size == 0:
            return []
        query = np.asarray(query_vector, dtype=np.float32).reshape(-1)
        if query.shape[0] != matrix.shape[1]:
            return []
        scores = matrix @ query
        count = min(limit, len(ids))
        if count <= 0:
            return []
        if count < len(ids):
            top = np.argpartition(-scores, count - 1)[:count]
        else:
            top = np.arange(len(ids))
        top = top[np.argsort(-scores[top])]
        return [(ids[int(i)], float(scores[int(i)])) for i in top]

    def bm25_search(self, query: str, limit: int = 24) -> list[tuple[str, float]]:
        tokens = fts_tokens(query)
        if not tokens:
            return []
        match = " OR ".join(f'"{token}"' for token in tokens)
        try:
            with self._conn() as conn:
                rows = conn.execute(
                    """
                    SELECT chunk_id, bm25(chunks_fts, 0.0, 1.0, 2.0, 1.5) AS score
                    FROM chunks_fts
                    WHERE chunks_fts MATCH ?
                    ORDER BY score ASC
                    LIMIT ?
                    """,
                    (match, limit),
                ).fetchall()
        except sqlite3.OperationalError:
            return []
        return [(row["chunk_id"], float(row["score"])) for row in rows]

    def get_chunks_by_ids(self, chunk_ids: list[str]) -> list[SearchHit]:
        if not chunk_ids:
            return []
        placeholders = ",".join("?" for _ in chunk_ids)
        sql = f"""
            SELECT c.chunk_id, c.doc_id, c.heading, c.text,
                   d.source, d.title, d.url
            FROM chunks c
            JOIN documents d ON d.doc_id = c.doc_id
            WHERE c.chunk_id IN ({placeholders})
        """
        with self._conn() as conn:
            rows = conn.execute(sql, chunk_ids).fetchall()
        by_id = {
            row["chunk_id"]: SearchHit(
                chunk_id=row["chunk_id"],
                doc_id=row["doc_id"],
                source=row["source"],
                title=row["title"],
                url=row["url"],
                heading=row["heading"],
                text=row["text"],
            )
            for row in rows
        }
        return [by_id[cid] for cid in chunk_ids if cid in by_id]

    # ----------------------------------------------------------------- stats
    def stats(self) -> dict:
        with self._conn() as conn:
            documents = conn.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
            chunks = conn.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()["n"]
            source_rows = conn.execute(
                """
                SELECT d.source AS source,
                       COUNT(DISTINCT d.doc_id) AS documents,
                       COUNT(c.chunk_id) AS chunks,
                       MAX(d.updated_at) AS updated_at
                FROM documents d
                LEFT JOIN chunks c ON c.doc_id = d.doc_id
                GROUP BY d.source
                ORDER BY d.source
                """
            ).fetchall()
            state_rows = conn.execute("SELECT * FROM source_state").fetchall()

        states = {row["source"]: dict(row) for row in state_rows}
        sources = []
        for row in source_rows:
            item = dict(row)
            state = states.get(item["source"], {})
            item["last_sync_at"] = state.get("last_sync_at") or item.get("updated_at")
            item["last_error"] = state.get("last_error")
            sources.append(item)

        info = self.embedding_info()
        return {
            "documents": documents,
            "chunks": chunks,
            "sources": sources,
            "last_sync_at": self.get_meta("last_sync_at"),
            "embedding_model": info["model"],
            "embedding_dim": info["dim"],
            "db_size_bytes": self.db_path.stat().st_size if self.db_path.exists() else 0,
        }
