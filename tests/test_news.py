from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import router
from app.rag.memory_store import MemoryStore, NullEmbedder
from app.rag.news import (
    NEWS_CACHE,
    GeminiSearchClient,
    build_news_digest,
    is_news_intent,
    parse_grounded_response,
)
from app.rag.pipeline import ChatPipeline


def test_is_news_intent_detects_cyber_news_queries() -> None:
    assert is_news_intent("Apa berita keamanan siber terbaru minggu ini?")
    assert is_news_intent("Sebutkan CVE terbaru dan zero-day yang sedang viral")
    assert is_news_intent("Tren serangan ransomware terkini di Indonesia")
    assert not is_news_intent("Apa itu SQL Injection dan bagaimana mencegahnya?")


def test_parse_grounded_response_extracts_citations_and_inline_refs() -> None:
    body = {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": "CISA merilis peringatan zero-day baru hari ini."}]
                },
                "groundingMetadata": {
                    "webSearchQueries": ["CISA zero day latest"],
                    "groundingChunks": [
                        {
                            "web": {
                                "uri": "https://www.cisa.gov/news-events/alerts",
                                "title": "CISA Alerts",
                            }
                        }
                    ],
                    "groundingSupports": [
                        {
                            "segment": {
                                "startIndex": 0,
                                "endIndex": len("CISA merilis peringatan zero-day baru hari ini."),
                                "text": "CISA merilis peringatan zero-day baru hari ini.",
                            },
                            "groundingChunkIndices": [0],
                        }
                    ],
                },
            }
        ]
    }
    parsed = parse_grounded_response(body, with_inline_citations=True)
    assert "[1]" in parsed.text
    assert len(parsed.sources) == 1
    assert parsed.sources[0].uri == "https://www.cisa.gov/news-events/alerts"
    assert parsed.queries == ["CISA zero day latest"]


def test_gemini_search_client_builds_digest_from_json() -> None:
    news_json = json.dumps(
        [
            {
                "title": "Kerentanan Kritis CVE-2026-9999 Dieksploitasi Aktif",
                "summary": "Celah eksekusi kode jarak jauh ditemukan pada perangkat VPN enterprise.",
                "category": "Kerentanan",
                "severity": "Kritis",
                "date": "2026-12-11",
                "source": "The Hacker News",
                "action": "Segera terapkan patch keamanan terbaru dari vendor.",
            }
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "AIzaFakeKey"
        payload = json.loads(request.content)
        assert payload["tools"] == [{"google_search": {}}]
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": f"```json\n{news_json}\n```"}]},
                        "groundingMetadata": {
                            "webSearchQueries": ["cybersecurity news latest"],
                            "groundingChunks": [
                                {
                                    "web": {
                                        "uri": "https://thehackernews.com/example",
                                        "title": "The Hacker News",
                                    }
                                }
                            ],
                        },
                    }
                ]
            },
        )

    client = GeminiSearchClient(
        api_key="AIzaFakeKey",
        model="gemini-2.5-flash",
        transport=httpx.MockTransport(handler),
    )
    result = client.generate([{"role": "user", "parts": [{"text": "berita"}]}], inline_citations=False)
    digest = build_news_digest(result, client.model, limit=6)
    assert digest["available"] is True
    assert len(digest["items"]) == 1
    assert digest["items"][0]["severity"] == "Kritis"
    assert digest["sources"][0]["url"] == "https://thehackernews.com/example"


def test_news_endpoint_without_key_and_with_mocked_gemini(monkeypatch) -> None:  # noqa: ANN001
    NEWS_CACHE._entries.clear()
    settings = SimpleNamespace(
        serverless=True,
        database_backend="memory",
        chunk_size=900,
        chunk_overlap=120,
        retrieval_top_k=6,
        retrieval_candidates=12,
        llm_api_key="",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_model="gemini-2.5-flash",
        llm_temperature=0.3,
        llm_max_tokens=4096,
        llm_timeout=30.0,
        admin_token="",
        cron_secret="",
        source_list=["gemini-news"],
        sync_interval_hours=24,
    )
    app = FastAPI()
    app.include_router(router)
    app.state.settings = settings
    app.state.store = MemoryStore()
    app.state.embedder = NullEmbedder()
    app.state.pipeline = ChatPipeline(app.state.store, app.state.embedder, settings, translator=None)

    fake_digest = {
        "available": True,
        "generated_at": "2026-12-12T08:00:00+00:00",
        "model": "gemini-2.5-flash",
        "items": [
            {
                "id": "abc123def456",
                "title": "Gelombang Serangan Ransomware Baru Menyasar Sektor Kesehatan",
                "summary": "Kelompok ransomware memanfaatkan kredensial VPN yang bocor.",
                "category": "Ransomware",
                "severity": "Tinggi",
                "date": "2026-12-12",
                "source": "BleepingComputer",
                "action": "Aktifkan MFA pada seluruh akses VPN dan isolasi backup offline.",
            }
        ],
        "sources": [{"title": "BleepingComputer", "url": "https://www.bleepingcomputer.com/news"}],
        "queries": ["ransomware news latest"],
    }
    monkeypatch.setattr("app.api.fetch_news_digest", lambda *_args, **_kwargs: fake_digest)

    with TestClient(app) as client:
        no_key = client.get("/api/news", headers={"X-LLM-Api-Key": "AIzaClientAttempt"})
        assert no_key.status_code == 200
        # Header klien diabaikan; tetap tidak tersedia bila server belum memiliki GEMINI_API_KEY
        assert no_key.json()["available"] is False

        settings.llm_api_key = "AIzaServerLiveKey"
        with_key = client.get("/api/news")
        assert with_key.status_code == 200
        body = with_key.json()
        assert body["available"] is True
        assert body["items"][0]["category"] == "Ransomware"
        # Pastikan berita terindeks otomatis ke MemoryStore di mode stateless
        assert app.state.store.count_documents(source="gemini-news") == 1
