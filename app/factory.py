from __future__ import annotations

import logging
from typing import Any

from .config import Settings
from .db import init_db
from .rag.embeddings import Embedder
from .rag.memory_store import MemoryStore, NullEmbedder
from .rag.remote_embeddings import RemoteEmbedder
from .rag.store import Store

logger = logging.getLogger(__name__)


def build_store(settings: Settings) -> Any:
    """SQLite lokal, Postgres+pgvector untuk produksi penuh, atau MemoryStore untuk Vercel stateless."""
    if settings.database_url:
        from .pg import init_pg_db
        from .rag.pg_store import PostgresStore

        init_pg_db(settings.database_url, settings.embedding_dim)
        return PostgresStore(settings.database_url, settings.embedding_dim)

    if settings.serverless:
        logger.info(
            "DATABASE_URL kosong di serverless; berjalan pada mode stateless "
            "(MemoryStore + Gemini live search)."
        )
        return MemoryStore()

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    init_db(settings.db_path)
    return Store(settings.db_path)


def build_embedder(settings: Settings) -> Any:
    """Embedding lokal, API OpenAI-compatible, atau NullEmbedder pada mode stateless."""
    if settings.embedding_provider == "none":
        return NullEmbedder()

    if settings.serverless and not settings.database_url:
        if settings.embedding_provider == "openai" and settings.embedding_api_key:
            return RemoteEmbedder(
                model_name=settings.embedding_model,
                base_url=settings.embedding_base_url,
                api_key=settings.embedding_api_key,
                dimension=settings.embedding_dim,
                batch_size=settings.embedding_batch_size,
                timeout=settings.embedding_timeout,
                send_dimensions=settings.embedding_send_dimensions,
            )
        return NullEmbedder()

    if settings.serverless and settings.embedding_provider == "local":
        raise RuntimeError(
            "EMBEDDING_PROVIDER=local tidak tersedia di Vercel/serverless. "
            "Set EMBEDDING_PROVIDER=openai beserta EMBEDDING_BASE_URL, "
            "EMBEDDING_API_KEY, EMBEDDING_MODEL, dan EMBEDDING_DIM."
        )

    if settings.embedding_provider == "openai":
        return RemoteEmbedder(
            model_name=settings.embedding_model,
            base_url=settings.embedding_base_url,
            api_key=settings.embedding_api_key,
            dimension=settings.embedding_dim,
            batch_size=settings.embedding_batch_size,
            timeout=settings.embedding_timeout,
            send_dimensions=settings.embedding_send_dimensions,
        )

    return Embedder(
        settings.embedding_model,
        batch_size=settings.embedding_batch_size,
        query_prefix=settings.embedding_query_prefix,
        passage_prefix=settings.embedding_passage_prefix,
        device=settings.embedding_device,
    )


def close_resource(resource: Any) -> None:
    close = getattr(resource, "close", None)
    if callable(close):
        close()
