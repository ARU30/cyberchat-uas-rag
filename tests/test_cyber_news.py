from __future__ import annotations

import xml.etree.ElementTree as ET

from app.rag import news
from app.rag.news import (
    REGION_INTERNATIONAL,
    REGION_NATIONAL,
    NewsFeed,
    _build_rss_only_digest,
    balance_by_region,
    is_cyber_relevant,
    parse_extra_feeds,
    parse_feed_entries,
)
from app.sources import build_sources
from app.sources.cyber_news_rss import CyberNewsRss

GOOGLE_NEWS_XML = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
  <title>BSSN peringatkan serangan ransomware ke instansi daerah - Kompas.com</title>
  <link>https://news.google.com/articles/abc</link>
  <pubDate>Fri, 11 Dec 2026 08:00:00 GMT</pubDate>
  <description>&lt;a href="x"&gt;BSSN peringatkan serangan ransomware ke instansi daerah&lt;/a&gt; Kompas.com</description>
  <source url="https://www.kompas.com">Kompas.com</source>
</item>
</channel></rss>"""

TECH_XML = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<item><title>Harga ponsel lipat terbaru turun</title><link>https://t.id/1</link>
  <description>Ulasan gadget.</description><pubDate>Fri, 11 Dec 2026 07:00:00 GMT</pubDate></item>
<item><title>Data pribadi jutaan pelanggan diduga bocor</title><link>https://t.id/2</link>
  <description>Peretas menjual data di forum.</description><pubDate>Fri, 11 Dec 2026 06:00:00 GMT</pubDate></item>
</channel></rss>"""


def test_feed_registry_covers_national_and_international() -> None:
    regions = {feed.region for feed in news.LIVE_CYBER_RSS_FEEDS}
    assert regions == {REGION_INTERNATIONAL, REGION_NATIONAL}
    assert all(feed.url.startswith("https://") for feed in news.LIVE_CYBER_RSS_FEEDS)


def test_google_news_entry_uses_publisher_and_cleans_title() -> None:
    feed = NewsFeed("Google News Indonesia", "https://news.google.com/rss", REGION_NATIONAL)
    rows = parse_feed_entries(ET.fromstring(GOOGLE_NEWS_XML), feed, per_feed=5)
    assert len(rows) == 1
    row = rows[0]
    assert row["title"] == "BSSN peringatkan serangan ransomware ke instansi daerah"
    assert row["source"] == "Kompas.com"
    assert row["region"] == REGION_NATIONAL
    assert row["category"] == "Ransomware"
    assert row["date"] == "2026-12-11"


def test_general_tech_feed_is_filtered_for_cyber_relevance() -> None:
    feed = NewsFeed("Tekno", "https://t.id/rss", REGION_NATIONAL, filter_cyber=True)
    rows = parse_feed_entries(ET.fromstring(TECH_XML), feed, per_feed=5)
    assert [r["url"] for r in rows] == ["https://t.id/2"]
    assert rows[0]["category"] == "Kebocoran Data"


def test_is_cyber_relevant() -> None:
    assert is_cyber_relevant("Situs pemerintah diretas kelompok hacker")
    assert is_cyber_relevant("Microsoft patches actively exploited zero-day")
    assert not is_cyber_relevant("Peluncuran mobil listrik baru di Jakarta")


def _article(title: str, region: str, ts: float) -> dict:
    return {
        "ts": ts,
        "title": title,
        "summary": f"Ringkasan {title}",
        "category": "Keamanan Siber",
        "severity": "Info",
        "date": "2026-12-11",
        "source": "Media",
        "region": region,
        "url": f"https://example.com/{title.replace(' ', '-')}",
        "action": "Lakukan patch.",
    }


def test_balance_by_region_mixes_national_and_international() -> None:
    articles = [_article(f"intl {i}", REGION_INTERNATIONAL, 100 - i) for i in range(10)]
    articles += [_article(f"id {i}", REGION_NATIONAL, 50 - i) for i in range(3)]
    articles.append(_article("intl 0", REGION_INTERNATIONAL, 1))  # duplikat
    picked = balance_by_region(articles, limit=6)
    assert len(picked) == 6
    assert sum(1 for a in picked if a["region"] == REGION_NATIONAL) == 3
    assert [a["ts"] for a in picked] == sorted((a["ts"] for a in picked), reverse=True)


def test_rss_digest_keeps_url_and_region() -> None:
    digest = _build_rss_only_digest([_article("id 1", REGION_NATIONAL, 1)], limit=3)
    item = digest["items"][0]
    assert item["region"] == REGION_NATIONAL
    assert item["url"].startswith("https://example.com/")


def test_parse_extra_feeds() -> None:
    feeds = parse_extra_feeds(
        "Media A|https://a.id/rss|nasional|filter;rusak;Blog B|https://b.com/feed|internasional"
    )
    assert feeds == (
        NewsFeed("Media A", "https://a.id/rss", REGION_NATIONAL, True),
        NewsFeed("Blog B", "https://b.com/feed", REGION_INTERNATIONAL, False),
    )


def test_cyber_news_source_builds_rag_documents(monkeypatch) -> None:
    def fake_fetch(limit, per_feed, feeds):
        return [
            _article("intl a", REGION_INTERNATIONAL, 2),
            _article("id b", REGION_NATIONAL, 1),
        ]

    monkeypatch.setattr("app.sources.cyber_news_rss.fetch_live_rss_articles", fake_fetch)
    source = build_sources(["cyber-news"])["cyber-news"]
    assert isinstance(source, CyberNewsRss)
    docs = source.fetch()
    assert len(docs) == 2
    assert all(doc.doc_id.startswith("cyber-news/") for doc in docs)
    assert docs[1].url == "https://example.com/id-b"
    assert "Berita Nasional" in docs[1].content
    assert "Tautan artikel asli" in docs[1].content
