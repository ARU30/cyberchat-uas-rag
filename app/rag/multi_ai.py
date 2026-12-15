"""Orkestrasi multi-sumber AI (Google Gemini, DeepSeek, Qwen) untuk sintesis keamanan siber.

Setiap sumber AI yang memiliki API key aktif di environment server dikueri secara paralel,
lalu hasilnya dirangkum menjadi satu jawaban terpadu oleh synthesizer utama (Gemini atau
sumber AI aktif pertama) lengkap dengan atribusi sumber.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

OPENROUTER_DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_DEFAULT_MODEL = "openrouter/free"
DEEPSEEK_DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEEPSEEK_DEFAULT_MODEL = "deepseek-chat"
QWEN_DEFAULT_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
QWEN_DEFAULT_MODEL = "qwen-plus"

_PROVIDER_SYSTEM_PROMPT = (
    "Anda adalah analis keamanan siber defensif. Berikan poin analisis teknis yang ringkas, "
    "akurat, dan bernilai tambah dalam Bahasa Indonesia (maksimal 220 kata): soroti akar risiko, "
    "indikator deteksi, dan langkah mitigasi praktis. Tolak permintaan serangan/eksploitasi ilegal."
)


@dataclass(slots=True)
class AIProviderSpec:
    id: str
    source_key: str
    name: str
    website: str
    base_url: str
    api_key: str
    model: str
    env_var: str

    @property
    def configured(self) -> bool:
        return bool(self.api_key.strip())


@dataclass(slots=True)
class AIKnowledgeInsight:
    provider_id: str
    source_key: str
    name: str
    model: str
    website: str
    content: str


QueryFn = Callable[[AIProviderSpec, list[dict[str, str]], float], Awaitable[str]]


def build_provider_specs(settings: Any) -> list[AIProviderSpec]:
    """Daftar seluruh sumber AI (Google Gemini, OpenRouter Free, DeepSeek, Qwen)."""
    gemini_key = (getattr(settings, "llm_api_key", "") or "").strip()
    gemini_base = (
        getattr(settings, "llm_base_url", "") or "https://generativelanguage.googleapis.com/v1beta/openai"
    ).strip()
    gemini_model = (getattr(settings, "llm_model", "") or "gemini-3.5-flash-lite").strip()

    openrouter_key = (getattr(settings, "openrouter_api_key", "") or "").strip()
    openrouter_base = (getattr(settings, "openrouter_base_url", "") or OPENROUTER_DEFAULT_BASE_URL).strip()
    openrouter_model = (getattr(settings, "openrouter_model", "") or OPENROUTER_DEFAULT_MODEL).strip()

    deepseek_key = (getattr(settings, "deepseek_api_key", "") or "").strip()
    deepseek_base = (getattr(settings, "deepseek_base_url", "") or DEEPSEEK_DEFAULT_BASE_URL).strip()
    deepseek_model = (getattr(settings, "deepseek_model", "") or DEEPSEEK_DEFAULT_MODEL).strip()

    qwen_key = (getattr(settings, "qwen_api_key", "") or "").strip()
    qwen_base = (getattr(settings, "qwen_base_url", "") or QWEN_DEFAULT_BASE_URL).strip()
    qwen_model = (getattr(settings, "qwen_model", "") or QWEN_DEFAULT_MODEL).strip()

    return [
        AIProviderSpec(
            id="gemini",
            source_key="gemini-news",
            name="Google Gemini",
            website="https://ai.google.dev",
            base_url=gemini_base,
            api_key=gemini_key,
            model=gemini_model,
            env_var="GEMINI_API_KEY",
        ),
        AIProviderSpec(
            id="openrouter",
            source_key="openrouter-ai",
            name="OpenRouter Free",
            website="https://openrouter.ai",
            base_url=openrouter_base,
            api_key=openrouter_key,
            model=openrouter_model,
            env_var="OPENROUTER_API_KEY",
        ),
        AIProviderSpec(
            id="deepseek",
            source_key="deepseek-ai",
            name="DeepSeek AI",
            website="https://www.deepseek.com",
            base_url=deepseek_base,
            api_key=deepseek_key,
            model=deepseek_model,
            env_var="DEEPSEEK_API_KEY",
        ),
        AIProviderSpec(
            id="qwen",
            source_key="qwen-ai",
            name="Qwen AI",
            website="https://qwen.ai",
            base_url=qwen_base,
            api_key=qwen_key,
            model=qwen_model,
            env_var="QWEN_API_KEY",
        ),
    ]


def describe_ai_providers(settings: Any) -> list[dict[str, Any]]:
    """Metadata publik status sumber AI (tanpa pernah membocorkan API key)."""
    return [
        {
            "id": spec.id,
            "source_key": spec.source_key,
            "name": spec.name,
            "website": spec.website,
            "model": spec.model,
            "env_var": spec.env_var,
            "configured": spec.configured,
        }
        for spec in build_provider_specs(settings)
    ]


def configured_secondary_providers(settings: Any) -> list[AIProviderSpec]:
    """Kembalikan DeepSeek dan/atau Qwen yang sudah memiliki API key aktif di server."""
    return [spec for spec in build_provider_specs(settings) if spec.id != "gemini" and spec.configured]


def any_ai_configured(settings: Any) -> bool:
    return any(spec.configured for spec in build_provider_specs(settings))


async def _default_query_provider(
    spec: AIProviderSpec,
    messages: list[dict[str, str]],
    timeout: float,
) -> str:
    extra_headers: dict[str, str] | None = None
    if spec.id == "openrouter":
        extra_headers = {
            "HTTP-Referer": "https://cyber-news-id.vercel.app",
            "X-Title": "CyberGuard ID",
        }
    async with AsyncOpenAI(
        api_key=spec.api_key,
        base_url=spec.base_url,
        timeout=timeout,
        max_retries=0,
        default_headers=extra_headers,
    ) as client:
        response = await client.chat.completions.create(
            model=spec.model,
            messages=messages,
            temperature=0.3,
            max_tokens=900,
        )
    return (response.choices[0].message.content or "").strip()


async def query_secondary_providers(
    question: str,
    context_summary: str,
    settings: Any,
    query_fn: QueryFn | None = None,
) -> list[AIKnowledgeInsight]:
    """Kueri DeepSeek (deepseek.com) dan Qwen (qwen.ai) secara paralel sebagai sumber pengetahuan."""
    providers = configured_secondary_providers(settings)
    if not providers:
        return []

    timeout = float(getattr(settings, "multi_ai_timeout", 35.0) or 35.0)
    runner = query_fn or _default_query_provider

    user_content = question
    if context_summary:
        user_content = (
            f"KONTEKS BERITA/DOKUMEN:\n{context_summary[:2400]}\n\n"
            f"PERTANYAAN PENGGUNA:\n{question}"
        )
    messages = [
        {"role": "system", "content": _PROVIDER_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    async def _call(spec: AIProviderSpec) -> AIKnowledgeInsight | None:
        try:
            text = await runner(spec, messages, timeout)
            text = (text or "").strip()
            if not text:
                return None
            return AIKnowledgeInsight(
                provider_id=spec.id,
                source_key=spec.source_key,
                name=spec.name,
                model=spec.model,
                website=spec.website,
                content=text[:2400],
            )
        except Exception as exc:
            logger.warning("Sumber AI %s (%s) gagal dihubungi: %s", spec.name, spec.model, str(exc)[:300])
            return None

    results = await asyncio.gather(*(_call(spec) for spec in providers))
    return [item for item in results if item is not None]


async def enrich_news_digest_with_multi_ai(
    digest: dict[str, Any],
    settings: Any,
    query_fn: QueryFn | None = None,
) -> dict[str, Any]:
    """Tambahkan sintesis lintas-AI (DeepSeek & Qwen) untuk berita keamanan siber terkini."""
    providers_meta = describe_ai_providers(settings)
    active_names = [p["name"] for p in providers_meta if p["configured"]]
    enriched = {**digest, "ai_providers": active_names or ["Live RSS"]}

    items = digest.get("items") or []
    secondary = configured_secondary_providers(settings)
    if not items or not secondary:
        return enriched

    headlines = "\n".join(
        f"- [{item.get('severity', 'Info')}] {item.get('title', '')} ({item.get('source', '')}): "
        f"{item.get('summary', '')[:200]}"
        for item in items[:6]
    )
    insights = await query_secondary_providers(
        question=(
            "Berdasarkan headline berita keamanan siber hari ini, berikan 2-3 kalimat rangkuman "
            "prioritas risiko terbesar dan tindakan defensif paling mendesak bagi tim TI."
        ),
        context_summary=headlines,
        settings=settings,
        query_fn=query_fn,
    )
    if insights:
        enriched["ai_insights"] = [
            {
                "provider": ins.name,
                "model": ins.model,
                "website": ins.website,
                "summary": ins.content[:600],
            }
            for ins in insights
        ]
        used_names = list(dict.fromkeys([*(enriched.get("ai_providers") or []), *(ins.name for ins in insights)]))
        enriched["ai_providers"] = used_names
    return enriched
