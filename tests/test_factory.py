from __future__ import annotations

import pytest

from app.config import Settings
from app.factory import build_embedder, build_store
from app.rag.memory_store import MemoryStore, NullEmbedder


def test_serverless_without_database_uses_stateless_memory_store() -> None:
    settings = Settings(
        serverless_mode=True,
        database_url="",
        embedding_provider="local",
    )
    store = build_store(settings)
    embedder = build_embedder(settings)
    assert isinstance(store, MemoryStore)
    assert isinstance(embedder, NullEmbedder)
    assert settings.database_backend == "memory"


def test_serverless_with_postgres_rejects_local_embedding() -> None:
    settings = Settings(
        serverless_mode=True,
        database_url="postgresql://user:pass@host.example/db",
        embedding_provider="local",
    )
    with pytest.raises(RuntimeError, match="EMBEDDING_PROVIDER=local"):
        build_embedder(settings)


def test_settings_picks_up_gemini_api_key_fallback(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaTestFallback")
    settings = Settings(llm_api_key="", embedding_api_key="")
    assert settings.llm_api_key == "AIzaTestFallback"
    assert settings.embedding_api_key == "AIzaTestFallback"
