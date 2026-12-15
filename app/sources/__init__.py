from __future__ import annotations

from .base import BaseSource
from .cyber_news_rss import CyberNewsRss
from .gemini_news import GeminiCyberNews
from .owasp_cheatsheets import OwaspCheatSheets
from .owasp_top10 import OwaspTop10

REGISTRY: dict[str, type[BaseSource]] = {
    "cyber-news": CyberNewsRss,
    "gemini-news": GeminiCyberNews,
    "owasp-cheatsheets": OwaspCheatSheets,
    "owasp-top10": OwaspTop10,
}

SOURCE_LABELS = {
    "cyber-news": "Berita Siber Nasional & Internasional (RSS Live)",
    "cyber-journals": "Jurnal & Arsip Berita Keamanan Siber (PDF/DOCX/MD/TXT/CSV)",
    "gemini-news": "Berita Keamanan Siber (Multi-AI)",
    "gemini-search": "Pencarian Berita Google (Gemini)",
    "openrouter-ai": "OpenRouter AI Free (openrouter.ai)",
    "deepseek-ai": "DeepSeek AI (deepseek.com)",
    "qwen-ai": "Qwen AI (qwen.ai)",
    "uas-dataset": "Dataset Multi-Format Berita Keamanan Siber",
    "upload": "Dokumen unggahan",
    "session-upload": "Lampiran sesi",
}


def build_sources(
    names: list[str],
    github_token: str = "",
    llm_api_key: str = "",
    llm_model: str = "",
    llm_base_url: str = "",
    news_extra_feeds: str = "",
) -> dict[str, BaseSource]:
    sources: dict[str, BaseSource] = {}
    for name in names:
        klass = REGISTRY.get(name)
        if klass is None:
            raise ValueError(f"Sumber tidak dikenal: {name}")
        if name == "gemini-news":
            sources[name] = GeminiCyberNews(
                github_token=github_token,
                api_key=llm_api_key,
                model=llm_model,
                base_url=llm_base_url,
            )
        elif name == "cyber-news":
            sources[name] = CyberNewsRss(github_token=github_token, extra_feeds=news_extra_feeds)
        else:
            sources[name] = klass(github_token=github_token)
    return sources
