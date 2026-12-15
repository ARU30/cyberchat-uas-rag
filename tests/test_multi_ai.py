from __future__ import annotations

import asyncio
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import router
from app.rag.generator import Generator
from app.rag.memory_store import MemoryStore, NullEmbedder
from app.rag.multi_ai import (
    AIProviderSpec,
    describe_ai_providers,
    enrich_news_digest_with_multi_ai,
)
from app.rag.pipeline import ChatPipeline


def _make_settings(
    gemini_key: str = "gemini-test-key",
    openrouter_key: str = "",
    deepseek_key: str = "",
    qwen_key: str = "",
) -> SimpleNamespace:
    return SimpleNamespace(
        serverless=True,
        database_backend="memory",
        chunk_size=900,
        chunk_overlap=120,
        retrieval_top_k=6,
        retrieval_candidates=12,
        llm_api_key=gemini_key,
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_model="gemini-3.5-flash-lite",
        llm_temperature=0.3,
        llm_max_tokens=4096,
        llm_timeout=30.0,
        openrouter_api_key=openrouter_key,
        openrouter_base_url="https://openrouter.ai/api/v1",
        openrouter_model="openrouter/free",
        deepseek_api_key=deepseek_key,
        deepseek_base_url="https://api.deepseek.com/v1",
        deepseek_model="deepseek-chat",
        qwen_api_key=qwen_key,
        qwen_base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        qwen_model="qwen-plus",
        multi_ai_timeout=20.0,
        admin_token="",
        cron_secret="",
        source_list=["gemini-news"],
        sync_interval_hours=24,
    )


def test_describe_ai_providers_lists_all_four_without_leaking_keys() -> None:
    settings = _make_settings(
        gemini_key="secret-gemini-123",
        openrouter_key="sk-or-v1-secret-openrouter",
        deepseek_key="sk-secret-deepseek",
        qwen_key="",
    )
    providers = describe_ai_providers(settings)
    by_id = {p["id"]: p for p in providers}
    assert set(by_id) == {"gemini", "openrouter", "deepseek", "qwen"}
    assert by_id["gemini"]["configured"] is True
    assert by_id["openrouter"]["configured"] is True
    assert by_id["openrouter"]["website"] == "https://openrouter.ai"
    assert by_id["openrouter"]["model"] == "openrouter/free"
    assert by_id["openrouter"]["env_var"] == "OPENROUTER_API_KEY"
    assert by_id["deepseek"]["configured"] is True
    assert by_id["deepseek"]["website"] == "https://www.deepseek.com"
    assert by_id["qwen"]["configured"] is False
    assert by_id["qwen"]["website"] == "https://qwen.ai"
    assert "secret-gemini-123" not in str(providers)
    assert "sk-or-v1-secret-openrouter" not in str(providers)
    assert "sk-secret-deepseek" not in str(providers)


def test_generator_synthesizes_gemini_openrouter_deepseek_and_qwen_together() -> None:
    settings = _make_settings(
        gemini_key="gemini-key",
        openrouter_key="openrouter-key",
        deepseek_key="deepseek-key",
        qwen_key="qwen-key",
    )
    gen = Generator(settings)
    called_providers: list[str] = []
    captured_prompt: dict[str, str] = {}

    async def fake_secondary(spec: AIProviderSpec, messages: list[dict[str, str]], timeout: float) -> str:
        called_providers.append(spec.id)
        if spec.id == "openrouter":
            return "OpenRouter Free: aktifkan backup immutable offline dan uji pemulihan berkala."
        if spec.id == "deepseek":
            return "DeepSeek: prioritaskan segmentasi jaringan dan deteksi anomali EDR."
        return "Qwen: terapkan Zero Trust, MFA tahan phishing, serta rotasi kredensial."

    async def fake_complete(messages, api_key_override, model_name):  # noqa: ANN001, ANN202
        captured_prompt["user"] = messages[-1]["content"]
        return "Rangkuman terpadu Gemini + OpenRouter [1] + DeepSeek [2] + Qwen [3] mengenai pertahanan ransomware."

    gen._multi_ai_query_fn = fake_secondary
    gen._complete = fake_complete

    answer, citations, mode = asyncio.run(
        gen.answer(
            question="Bagaimana strategi pertahanan terbaik menghadapi ransomware modern?",
            hits=[],
            history=[],
            use_news_search=False,
        )
    )

    assert mode == "llm"
    assert set(called_providers) == {"openrouter", "deepseek", "qwen"}
    assert "OpenRouter Free" in captured_prompt["user"]
    assert "DeepSeek AI" in captured_prompt["user"]
    assert "Qwen AI" in captured_prompt["user"]
    assert "Rangkuman terpadu" in answer
    sources = [c.source for c in citations]
    assert "openrouter-ai" in sources
    assert "deepseek-ai" in sources
    assert "qwen-ai" in sources


def test_generator_falls_back_to_openrouter_deepseek_and_qwen_if_gemini_fails() -> None:
    settings = _make_settings(
        gemini_key="gemini-key",
        openrouter_key="openrouter-key",
        deepseek_key="deepseek-key",
        qwen_key="qwen-key",
    )
    gen = Generator(settings)

    async def fake_secondary(spec: AIProviderSpec, messages: list[dict[str, str]], timeout: float) -> str:
        return f"Analisis pertahanan dari {spec.name}."

    async def failing_gemini(messages, api_key_override, model_name):  # noqa: ANN001, ANN202
        raise RuntimeError("Gemini sementara gagal")

    gen._multi_ai_query_fn = fake_secondary
    gen._complete = failing_gemini

    answer, citations, mode = asyncio.run(
        gen.answer(
            question="Apa itu Zero Trust Architecture?",
            hits=[],
            history=[],
            use_news_search=False,
        )
    )

    assert mode == "llm"
    assert "OpenRouter Free" in answer
    assert "DeepSeek AI" in answer
    assert "Qwen AI" in answer
    assert {c.source for c in citations} == {"openrouter-ai", "deepseek-ai", "qwen-ai"}


def test_enrich_news_digest_with_multi_ai_adds_insights() -> None:
    settings = _make_settings(
        gemini_key="gemini-key",
        openrouter_key="openrouter-key",
        deepseek_key="deepseek-key",
        qwen_key="qwen-key",
    )
    digest = {
        "available": True,
        "generated_at": "2026-12-12T10:00:00+00:00",
        "model": "gemini-3.5-flash-lite · Live RSS",
        "items": [
            {
                "id": "abc123",
                "title": "Celah Kritis CVE-2026-145705 pada Server Web",
                "summary": "Kerentanan eksploitasi jarak jauh aktif diserang.",
                "severity": "Kritis",
                "source": "The Hacker News",
            }
        ],
        "sources": [],
    }

    async def fake_secondary(spec: AIProviderSpec, messages: list[dict[str, str]], timeout: float) -> str:
        return f"Prioritas patch segera menurut {spec.name}."

    enriched = asyncio.run(enrich_news_digest_with_multi_ai(digest, settings, query_fn=fake_secondary))
    assert "Google Gemini" in enriched["ai_providers"]
    assert "OpenRouter Free" in enriched["ai_providers"]
    assert "DeepSeek AI" in enriched["ai_providers"]
    assert "Qwen AI" in enriched["ai_providers"]
    assert len(enriched["ai_insights"]) == 3


def test_stats_endpoint_exposes_ai_providers_status() -> None:
    settings = _make_settings(gemini_key="g", openrouter_key="or", deepseek_key="d", qwen_key="")
    app = FastAPI()
    app.include_router(router)
    app.state.settings = settings
    app.state.store = MemoryStore()
    app.state.embedder = NullEmbedder()
    app.state.translator = None
    app.state.sync_manager = SimpleNamespace(running=False, status=lambda: {"running": False, "phase": "idle"})
    app.state.pipeline = ChatPipeline(app.state.store, app.state.embedder, settings, translator=None)

    with TestClient(app) as client:
        res = client.get("/api/stats")

    assert res.status_code == 200
    body = res.json()
    assert body["llm_configured"] is True
    providers = {p["id"]: p for p in body["ai_providers"]}
    assert providers["gemini"]["configured"] is True
    assert providers["openrouter"]["configured"] is True
    assert providers["deepseek"]["configured"] is True
    assert providers["qwen"]["configured"] is False
