from __future__ import annotations

import logging

from ..models import SourceDoc
from ..rag.news import (
    DEFAULT_NEWS_MODEL,
    MAX_NEWS_ITEMS,
    fetch_news_digest,
    grounding_available,
    news_digest_to_markdown,
)
from .base import BaseSource

logger = logging.getLogger(__name__)


class GeminiCyberNews(BaseSource):
    """Dataset berita keamanan siber terkini via Gemini API + Google Search grounding."""

    name = "gemini-news"

    def __init__(
        self,
        github_token: str = "",
        api_key: str = "",
        model: str = DEFAULT_NEWS_MODEL,
        base_url: str = "",
        limit: int = MAX_NEWS_ITEMS,
    ) -> None:
        self.github_token = github_token
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.limit = limit

    def fetch(self) -> list[SourceDoc]:
        if not grounding_available(self.api_key, self.base_url):
            raise RuntimeError(
                "API key Gemini (LLM_API_KEY atau GEMINI_API_KEY) belum diatur untuk sumber gemini-news."
            )

        digest = fetch_news_digest(api_key=self.api_key, model=self.model, limit=self.limit)
        sources = digest.get("sources") or []
        default_url = sources[0]["url"] if sources else None

        docs: list[SourceDoc] = []
        for item in digest.get("items") or []:
            content = news_digest_to_markdown(item, sources)
            docs.append(
                SourceDoc(
                    doc_id=f"gemini-news/{item['id']}",
                    source=self.name,
                    title=item["title"],
                    url=default_url,
                    content=content,
                )
            )
        logger.info("GeminiCyberNews mengambil %s berita keamanan siber terkini", len(docs))
        return docs
