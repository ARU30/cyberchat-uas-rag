from __future__ import annotations

import re

import psycopg

_DIM_RE = re.compile(r"vector\((\d+)\)")

_BASE_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS documents (
        doc_id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        title TEXT NOT NULL,
        url TEXT,
        content_hash TEXT NOT NULL,
        chunk_count INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source)",
    """
    CREATE TABLE IF NOT EXISTS source_state (
        source TEXT PRIMARY KEY,
        last_sync_at TEXT,
        last_error TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    """,
)


def normalize_database_url(url: str) -> str:
    url = url.strip()
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


def configure_connection(conn: psycopg.Connection) -> None:
    """Pastikan tipe pgvector terlihat, termasuk saat ekstensi ada di schema lain."""
    conn.execute("SET search_path TO public, extensions")
    # Callback pool harus meninggalkan koneksi dalam status idle, bukan INTRANS.
    conn.commit()


def _schema_statements(dim: int) -> tuple[str, ...]:
    statements = [
        *_BASE_STATEMENTS,
        f"""
        CREATE TABLE IF NOT EXISTS chunks (
            chunk_id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL DEFAULT 0,
            title TEXT NOT NULL,
            heading TEXT,
            text TEXT NOT NULL,
            embedding vector({dim}) NOT NULL,
            fts tsvector GENERATED ALWAYS AS (
                to_tsvector(
                    'simple',
                    coalesce(title, '') || ' ' || coalesce(heading, '') || ' ' || text
                )
            ) STORED
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id)",
        "CREATE INDEX IF NOT EXISTS idx_chunks_fts ON chunks USING gin (fts)",
    ]
    # HNSW pgvector hanya mendukung vektor hingga 2000 dimensi.
    if dim <= 2000:
        statements.append(
            "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw "
            "ON chunks USING hnsw (embedding vector_cosine_ops)"
        )
    return tuple(statements)


def _embedding_dimension(conn: psycopg.Connection) -> int | None:
    row = conn.execute(
        """
        SELECT format_type(a.atttypid, a.atttypmod) AS column_type
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relname = 'chunks'
          AND n.nspname = current_schema()
          AND a.attname = 'embedding'
          AND NOT a.attisdropped
        """
    ).fetchone()
    if not row:
        return None
    match = _DIM_RE.search(row[0])
    return int(match.group(1)) if match else None


def init_pg_db(database_url: str, dim: int) -> None:
    """Buat skema Postgres + pgvector. Idempoten, dipanggil saat cold start."""
    dim = int(dim)
    if not 1 <= dim <= 16000:
        raise ValueError("EMBEDDING_DIM harus berada di antara 1 dan 16000")

    url = normalize_database_url(database_url)
    try:
        with psycopg.connect(url, connect_timeout=15, prepare_threshold=None) as conn:
            configure_connection(conn)
            try:
                conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            except psycopg.Error as exc:
                raise RuntimeError(
                    "Ekstensi pgvector tidak tersedia. Aktifkan pgvector pada database "
                    "(Neon/Supabase/Vercel Postgres) lalu deploy ulang."
                ) from exc

            for statement in _schema_statements(dim):
                conn.execute(statement)

            actual = _embedding_dimension(conn)
            if actual is not None and actual != dim:
                raise RuntimeError(
                    f"Tabel chunks memakai vector({actual}), tetapi EMBEDDING_DIM={dim}. "
                    "Gunakan database baru atau lakukan reindex/migrasi dimensi."
                )
            conn.commit()
    except psycopg.OperationalError as exc:
        raise RuntimeError(
            "Tidak dapat terhubung ke DATABASE_URL. Gunakan connection string "
            "Postgres yang benar (disarankan endpoint pooler)."
        ) from exc
