from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ..models import SearchHit, SourceDoc, TextChunk
from ..pg import configure_connection, normalize_database_url
from .ranking import HybridRanking
from .utils import fts_tokens, sha256, utcnow, vector_literal


class PostgresStore(HybridRanking):
    """Vector store Postgres + pgvector untuk deployment serverless."""

    def __init__(self, database_url: str, dim: int) -> None:
        self.database_url = normalize_database_url(database_url)
        self.dim = int(dim)
        self._pool = ConnectionPool(
            conninfo=self.database_url,
            min_size=0,
            max_size=3,
            timeout=10,
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            configure=configure_connection,
            check=ConnectionPool.check_connection,
            open=False,
        )
        self._pool.open(wait=True, timeout=10)

    def close(self) -> None:
        self._pool.close()

    def invalidate(self) -> None:
        return None

    # ------------------------------------------------------------------ meta
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = %s", (key,)).fetchone()
        return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO meta(key, value) VALUES (%s, %s)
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
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT doc_id, content_hash FROM documents WHERE source = %s",
                (source,),
            ).fetchall()
        return {row["doc_id"]: row["content_hash"] for row in rows}

    def list_documents(
        self, source: str | None = None, limit: int = 100, offset: int = 0
    ) -> list[dict]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT doc_id, source, title, url, chunk_count, updated_at
                FROM documents
                WHERE (%s::text IS NULL OR source = %s::text)
                ORDER BY updated_at DESC, title ASC
                LIMIT %s OFFSET %s
                """,
                (source, source, limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    def count_documents(self, source: str | None = None) -> int:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM documents WHERE (%s::text IS NULL OR source = %s::text)",
                (source, source),
            ).fetchone()
        return int(row["n"])

    def upsert_documents(
        self,
        entries: list[tuple[SourceDoc, list[TextChunk], np.ndarray]],
    ) -> int:
        if not entries:
            return 0

        stamp = utcnow()
        inserted = 0

        with self._pool.connection() as conn, conn.transaction():
            for doc, chunks, vectors in entries:
                if len(chunks) != len(vectors):
                    raise ValueError(f"Jumlah chunk dan vektor tidak sama untuk {doc.doc_id}")

                matrix = np.asarray(vectors, dtype=np.float32)
                if matrix.ndim != 2 or matrix.shape[0] != len(chunks):
                    raise ValueError(f"Bentuk matriks vektor tidak valid untuk {doc.doc_id}")
                if matrix.shape[1] != self.dim:
                    raise ValueError(
                        f"Dimensi vektor {matrix.shape[1]} tidak cocok dengan "
                        f"EMBEDDING_DIM={self.dim} untuk {doc.doc_id}"
                    )

                content_hash = sha256(doc.content)
                conn.execute(
                    """
                    INSERT INTO documents(
                        doc_id, source, title, url, content_hash, chunk_count, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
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

                conn.execute("DELETE FROM chunks WHERE doc_id = %s", (doc.doc_id,))

                rows = []
                for ordinal, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)):
                    rows.append(
                        (
                            f"{doc.doc_id}::{ordinal}",
                            doc.doc_id,
                            ordinal,
                            doc.title,
                            chunk.heading,
                            chunk.text,
                            vector_literal(vector),
                        )
                    )
                if rows:
                    with conn.cursor() as cursor:
                        cursor.executemany(
                            """
                            INSERT INTO chunks(
                                chunk_id, doc_id, ordinal, title, heading, text, embedding
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
                            """,
                            rows,
                        )
                inserted += len(rows)

        return inserted

    def delete_documents(self, doc_ids: list[str]) -> int:
        if not doc_ids:
            return 0
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM chunks WHERE doc_id = ANY(%s)",
                (doc_ids,),
            ).fetchone()
            conn.execute(
                "DELETE FROM documents WHERE doc_id = ANY(%s)",
                (doc_ids,),
            )
        return int(row["n"])

    def record_source_state(self, source: str, error: str | None = None) -> None:
        stamp = None if error else utcnow()
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO source_state(source, last_sync_at, last_error)
                VALUES (%s, %s, %s)
                ON CONFLICT(source) DO UPDATE SET
                    last_sync_at = COALESCE(
                        excluded.last_sync_at, source_state.last_sync_at
                    ),
                    last_error = excluded.last_error
                """,
                (source, stamp, error),
            )

    # ------------------------------------------------------------- retrieval
    def vector_search(self, query_vector: np.ndarray, limit: int = 24) -> list[tuple[str, float]]:
        if limit <= 0:
            return []
        literal = vector_literal(query_vector)
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT chunk_id, 1 - (embedding <=> %s::vector) AS score
                FROM chunks
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (literal, literal, limit),
            ).fetchall()
        return [(row["chunk_id"], float(row["score"])) for row in rows]

    def bm25_search(self, query: str, limit: int = 24) -> list[tuple[str, float]]:
        tokens = fts_tokens(query)
        if not tokens or limit <= 0:
            return []
        tsquery = " | ".join(tokens)
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT chunk_id, ts_rank_cd(fts, to_tsquery('simple', %s)) AS score
                FROM chunks
                WHERE fts @@ to_tsquery('simple', %s)
                ORDER BY score DESC
                LIMIT %s
                """,
                (tsquery, tsquery, limit),
            ).fetchall()
        return [(row["chunk_id"], float(row["score"])) for row in rows]

    def get_chunks_by_ids(self, chunk_ids: list[str]) -> list[SearchHit]:
        if not chunk_ids:
            return []
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT c.chunk_id, c.doc_id, c.heading, c.text,
                       d.source, d.title, d.url
                FROM chunks c
                JOIN documents d ON d.doc_id = c.doc_id
                WHERE c.chunk_id = ANY(%s)
                """,
                (chunk_ids,),
            ).fetchall()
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
        with self._pool.connection() as conn:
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
            db_size = conn.execute("SELECT pg_database_size(current_database()) AS n").fetchone()[
                "n"
            ]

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
            "db_size_bytes": int(db_size),
        }
