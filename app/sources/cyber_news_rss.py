from __future__ import annotations

import hashlib
import logging

from ..models import SourceDoc
from ..rag.news import (
    REGION_INTERNATIONAL,
    REGION_LABELS,
    REGION_NATIONAL,
    all_news_feeds,
    fetch_live_rss_articles,
)
from .base import BaseSource

logger = logging.getLogger(__name__)


def article_to_markdown(article: dict) -> str:
    region = REGION_LABELS.get(article.get("region", ""), "Internasional")
    lines = [
        f"# {article['title']}",
        "",
        f"**Tanggal:** {article.get('date') or '-'} · **Cakupan:** Berita {region} · "
        f"**Sumber:** {article.get('source') or '-'} · **Kategori:** {article.get('category') or '-'} · "
        f"**Tingkat:** {article.get('severity') or '-'}",
        "",
        article.get("summary") or article["title"],
    ]
    if article.get("url"):
        lines += ["", f"Tautan artikel asli: {article['url']}"]
    return "\n".join(lines)


class CyberNewsRss(BaseSource):
    """Berita keamanan siber nasional & internasional dari feed RSS/Atom ke basis RAG.

    Tidak membutuhkan API key: setiap artikel menjadi satu dokumen dengan URL aslinya,
    di-chunk dan di-embed seperti dokumen OWASP sehingga bisa dicari lewat hybrid retrieval.
    Artikel yang sudah keluar dari feed akan dibersihkan saat sinkronisasi berikutnya.
    """

    name = "cyber-news"

    def __init__(
        self,
        github_token: str = "",
        extra_feeds: str = "",
        per_feed: int = 10,
        max_items: int = 120,
    ) -> None:
        self.feeds = all_news_feeds(extra_feeds)
        self.per_feed = per_feed
        self.max_items = max_items

    def fetch(self) -> list[SourceDoc]:
        articles = fetch_live_rss_articles(
            limit=self.max_items, per_feed=self.per_feed, feeds=self.feeds
        )
        if not articles:
            raise RuntimeError("Semua feed berita keamanan siber gagal dimuat (cek koneksi internet).")

        docs: list[SourceDoc] = []
        for article in articles:
            key = (article.get("url") or article["title"]).encode("utf-8")
            docs.append(
                SourceDoc(
                    doc_id=f"{self.name}/{hashlib.sha1(key).hexdigest()[:16]}",
                    source=self.name,
                    title=article["title"],
                    url=article.get("url") or None,
                    content=article_to_markdown(article),
                )
            )
        national = sum(1 for a in articles if a.get("region") == REGION_NATIONAL)
        international = sum(
            1 for a in articles if a.get("region", REGION_INTERNATIONAL) == REGION_INTERNATIONAL
        )
        logger.info(
            "CyberNewsRss: %s artikel (%s nasional, %s internasional)",
            len(docs),
            national,
            international,
        )
        return docs
