from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CyberGuard ID"
    data_dir: Path = BASE_DIR / "data"

    # Postgres untuk deployment serverless (Vercel). Kosong = SQLite lokal.
    database_url: str = ""
    serverless_mode: bool = False

    # LLM OpenAI-compatible (default: Google AI / Gemini API)
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    llm_api_key: str = ""
    llm_model: str = "gemini-3.5-flash-lite"
    llm_temperature: float = 0.3
    llm_max_tokens: int = 4096
    llm_timeout: float = 90.0

    # Sumber pengetahuan AI tambahan (OpenRouter Free, DeepSeek, Qwen) untuk sintesis multi-AI
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_api_key: str = ""
    openrouter_model: str = "openrouter/free"
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    qwen_base_url: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    qwen_api_key: str = ""
    qwen_model: str = "qwen-plus"
    multi_ai_timeout: float = 35.0

    # Embeddings
    embedding_provider: Literal["local", "openai", "none"] = "local"
    embedding_model: str = "intfloat/multilingual-e5-small"
    embedding_batch_size: int = 32
    embedding_device: str = "auto"
    embedding_query_prefix: str = "query: "
    embedding_passage_prefix: str = "passage: "
    embedding_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    embedding_api_key: str = ""
    embedding_dim: int = 384
    embedding_timeout: float = 60.0
    embedding_send_dimensions: bool | None = None

    # Retrieval / chunking / UAS strict grounding & RL reranking
    retrieval_top_k: int = 6
    retrieval_candidates: int = 24
    chunk_size: int = 900
    chunk_overlap: int = 120
    chunk_strategy: Literal["recursive", "fixed"] = "recursive"
    strict_grounding: bool = True
    reranker_enabled: bool = True
    ood_vector_threshold: float = 0.785
    ood_combined_threshold: float = 0.28

    # Terjemahan kutipan ke Bahasa Indonesia (berjalan lokal, mode ekstraktif)
    translate_to_indonesian: bool = True
    translation_model: str = "Helsinki-NLP/opus-mt-en-id"
    translation_max_chars: int = 420

    # Opsional: token GitHub untuk menaikkan rate limit API (tanpa token: 60 req/jam)
    github_token: str = ""

    # Auto sync — hanya berita keamanan siber nasional & internasional (tanpa OWASP)
    sync_enabled: bool = True
    sync_interval_hours: int = 6
    sync_on_startup: bool = True
    enabled_sources: str = "cyber-news"
    # Feed berita tambahan: "Nama|URL|nasional;Nama2|URL2|internasional|filter"
    news_extra_feeds: str = ""

    # Admin
    admin_token: str = ""

    # Vercel Cron
    cron_secret: str = ""

    @model_validator(mode="after")
    def _apply_google_api_key_fallback(self) -> Settings:
        fallback_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if not self.llm_api_key and fallback_key:
            self.llm_api_key = fallback_key
        if not self.embedding_api_key and fallback_key:
            self.embedding_api_key = fallback_key
        dashscope_key = (os.getenv("DASHSCOPE_API_KEY") or "").strip()
        if not self.qwen_api_key and dashscope_key:
            self.qwen_api_key = dashscope_key
        return self

    @property
    def db_path(self) -> Path:
        return self.data_dir / "cyberchat.sqlite3"

    @property
    def serverless(self) -> bool:
        """Deteksi runtime serverless (Vercel/Lambda) atau override manual."""
        return (
            self.serverless_mode
            or bool(os.getenv("VERCEL"))
            or bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
        )

    @property
    def database_backend(self) -> str:
        if self.database_url:
            return "postgres"
        if self.serverless:
            return "memory"
        return "sqlite"

    @property
    def source_list(self) -> list[str]:
        return [s.strip() for s in self.enabled_sources.split(",") if s.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
