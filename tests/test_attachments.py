from __future__ import annotations

from types import SimpleNamespace

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import router
from app.models import ChatAttachment, SearchHit
from app.rag.attachments import (
    build_upload_guide_answer,
    detect_owasp_topics,
    is_upload_intent,
    retrieve_attachment_hits,
)
from app.rag.pipeline import ChatPipeline


class FakeStore:
    def hybrid_search(self, query, vector, limit=6, candidates=24):  # noqa: ANN001, ANN201
        return [
            SearchHit(
                chunk_id="kb::0",
                doc_id="owasp-top10/a01",
                source="owasp-top10",
                title="A01:2021 – Broken Access Control",
                url="https://owasp.org/Top10/A01_2021-Broken_Access_Control/",
                heading="How to Prevent",
                text="Terapkan kontrol akses di sisi server dengan prinsip deny by default.",
            )
        ]

    def keyword_hits(self, query, limit=6):  # noqa: ANN001, ANN201
        return self.hybrid_search(query, None, limit=limit)


class FakeEmbedder:
    is_loaded = True

    def encode_query(self, text: str) -> np.ndarray:
        return np.ones(4, dtype=np.float32)


def make_test_client(
    serverless: bool = True,
    llm_api_key: str = "",
    llm_model: str = "gemini-3.5-flash-lite",
) -> TestClient:
    settings = SimpleNamespace(
        serverless=serverless,
        chunk_size=900,
        chunk_overlap=120,
        retrieval_top_k=6,
        retrieval_candidates=12,
        llm_api_key=llm_api_key,
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_model=llm_model,
        llm_temperature=0.2,
        llm_max_tokens=1200,
        llm_timeout=30.0,
        admin_token="rahasia",
        cron_secret="",
        source_list=["owasp-top10"],
        database_backend="postgres" if serverless else "sqlite",
        sync_interval_hours=24,
    )
    app = FastAPI()
    app.include_router(router)
    app.state.settings = settings
    app.state.store = FakeStore()
    app.state.embedder = FakeEmbedder()
    app.state.pipeline = ChatPipeline(app.state.store, app.state.embedder, settings, translator=None)
    return TestClient(app)


def test_is_upload_intent_matches_document_upload_requests() -> None:
    positives = [
        "Saya ingin mengupload dokumen mengenai OWASP 10",
        "Bagaimana cara upload file OWASP Top 10 di sini?",
        "Mau unggah PDF OWASP 10 dong",
        "Bisa lampirkan dokumen OWASP Top 10 ke chatbot ini?",
        "How to upload a PDF document about OWASP Top 10?",
    ]
    for prompt in positives:
        assert is_upload_intent(prompt), f"Seharusnya terdeteksi sebagai niat upload: {prompt}"


def test_is_upload_intent_ignores_file_upload_security_questions() -> None:
    negatives = [
        "Bagaimana cara mencegah kerentanan file upload?",
        "Apa itu unrestricted file upload vulnerability?",
        "Jelaskan OWASP File Upload Cheat Sheet",
        "Cara mengamankan fitur upload file dari webshell dan malware",
        "Apa itu OWASP Top 10 A01 Broken Access Control?",
    ]
    for prompt in negatives:
        assert not is_upload_intent(prompt), f"Tidak boleh dianggap panduan upload UI: {prompt}"


def test_detect_owasp_topics() -> None:
    sample = (
        "# Laporan Audit OWASP Top 10\n"
        "Temuan pertama adalah A01:2021 Broken Access Control (IDOR) pada API profil.\n"
        "Temuan kedua adalah SQL Injection pada endpoint pencarian.\n"
        "Temuan ketiga adalah Server-Side Request Forgery (SSRF) pada webhook."
    )
    topics = detect_owasp_topics(sample)
    assert "A01: Broken Access Control" in topics
    assert "A03: Injection" in topics
    assert "A10: Server-Side Request Forgery (SSRF)" in topics


def test_retrieve_attachment_hits_prioritizes_matching_section() -> None:
    content = (
        "# Ringkasan Audit\n"
        "Dokumen ini membahas keamanan aplikasi internal perusahaan secara umum.\n\n"
        "## A01 Broken Access Control\n"
        "Pengguna biasa dapat mengakses endpoint admin /api/users/123 tanpa verifikasi peran.\n\n"
        "## A03 SQL Injection\n"
        "Query dibangun dengan string concatenation. Gunakan parameterized query."
    )
    att = ChatAttachment(title="audit-owasp.md", content=content)
    hits = retrieve_attachment_hits([att], "Bagaimana temuan A03 SQL Injection di dokumen ini?", limit=2)
    assert hits
    assert hits[0].source == "session-upload"
    assert "SQL Injection" in hits[0].text or "A03" in (hits[0].heading or "")


def test_chat_document_extract_works_without_admin_token() -> None:
    sample_md = (
        b"# Catatan OWASP Top 10\n\n"
        b"## A01: Broken Access Control\n"
        b"Pastikan setiap endpoint memeriksa otorisasi pengguna di sisi server.\n\n"
        b"## A03: Injection\n"
        b"Gunakan parameterized query dan validasi input untuk mencegah SQL Injection.\n"
    )

    with make_test_client(serverless=True) as client:
        response = client.post(
            "/api/chat/document",
            files={"file": ("owasp-top10-notes.md", sample_md, "text/markdown")},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "owasp-top10-notes.md"
    assert body["chunks"] >= 1
    assert body["truncated"] is False
    assert "A01: Broken Access Control" in body["owasp_topics"]
    assert "A03: Injection" in body["owasp_topics"]


def test_chat_document_rejects_unsupported_extension_and_short_text() -> None:
    with make_test_client(serverless=True) as client:
        bad_ext = client.post(
            "/api/chat/document",
            files={"file": ("script.exe", b"binary content" * 20, "application/octet-stream")},
        )
        short_txt = client.post(
            "/api/chat/document",
            files={"file": ("pendek.txt", b"terlalu pendek", "text/plain")},
        )

    assert bad_ext.status_code == 415
    assert short_txt.status_code == 422


def test_chat_answers_upload_intent_with_guide_mode() -> None:
    with make_test_client(serverless=True) as client:
        response = client.post(
            "/api/chat",
            json={"message": "Saya ingin mengupload dokumen mengenai OWASP 10"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "guide"
    assert "4 MB" in body["answer"]
    assert "OWASP Top 10" in body["answer"]
    assert body["citations"] == []


def test_chat_answers_with_session_attachment_and_owasp_kb() -> None:
    attachment_content = (
        "# Laporan OWASP Top 10 Internal\n\n"
        "## A01 Broken Access Control\n"
        "Ditemukan celah IDOR pada endpoint /api/orders/{id} karena tidak memeriksa kepemilikan.\n"
        "Rekomendasi: validasi user_id pemilik order pada server."
    )
    with make_test_client(serverless=True) as client:
        response = client.post(
            "/api/chat",
            json={
                "message": "Jelaskan temuan A01 pada dokumen yang saya unggah ini",
                "attachments": [
                    {"title": "laporan-owasp10.md", "content": attachment_content},
                ],
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "extractive"
    assert "A01: Broken Access Control" in body["answer"]
    assert "laporan-owasp10.md" in body["answer"]
    sources = [item["source"] for item in body["citations"]]
    assert "session-upload" in sources
    assert "owasp-top10" in sources


def test_build_upload_guide_reflects_local_vs_serverless_limit() -> None:
    assert "4 MB" in build_upload_guide_answer(serverless=True, message="upload owasp 10")
    assert "10 MB" in build_upload_guide_answer(serverless=False, message="upload owasp 10")


def test_chat_uses_server_google_ai_key_and_ignores_client_override() -> None:
    with make_test_client(
        serverless=True,
        llm_api_key="AIzaServerKey",
        llm_model="gemini-2.5-pro",
    ) as client:
        async def fake_complete(messages, api_key_override, model_name):  # noqa: ANN001, ANN202
            # Header X-LLM-Api-Key / X-LLM-Model dari klien harus diabaikan (override = None).
            assert api_key_override is None
            # Legacy gemini-2.5-pro otomatis dialihkan ke gemini-3.8-flash
            assert model_name == "gemini-3.8-flash"
            return "Analisis mendalam SQL Injection dari Google AI [1]."

        client.app.state.pipeline.generator._complete = fake_complete
        ok = client.post(
            "/api/chat",
            headers={
                "X-LLM-Api-Key": "AIzaAttackerOverride",
                "X-LLM-Model": "malicious-model",
            },
            json={"message": "Apa itu SQL Injection?"},
        )

    assert ok.status_code == 200
    body = ok.json()
    assert body["mode"] == "llm"
    assert "Google AI" in body["answer"]


def test_general_question_with_google_ai_is_not_restricted_to_owasp_db() -> None:
    with make_test_client(
        serverless=True,
        llm_api_key="AIzaServerKey",
        llm_model="gemini-3.5-flash-lite",
    ) as client:
        captured: dict = {}

        async def fake_complete(messages, api_key_override, model_name):  # noqa: ANN001, ANN202
            captured["user_prompt"] = messages[-1]["content"]
            return "Penjelasan lengkap Ransomware, SIEM, dan strategi backup 3-2-1 dari Google AI."

        client.app.state.pipeline.generator._complete = fake_complete
        res = client.post(
            "/api/chat",
            json={"message": "Jelaskan cara kerja ransomware dan strategi pemulihan backup 3-2-1"},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "llm"
    # Tidak memaksakan kutipan OWASP A01 yang tidak relevan pada pertanyaan umum
    assert body["citations"] == []
    assert "Broken Access Control" not in captured["user_prompt"]
    assert "Ransomware" in body["answer"]
