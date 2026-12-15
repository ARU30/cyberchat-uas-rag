"""Pengujian kepatuhan fitur UAS: preprocessing, multi-format extractor, dual chunking,
RL reranker, strict grounding + OOD rejection, dan API evaluasi/feedback."""

from __future__ import annotations

import asyncio
import json
import zipfile
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import router
from app.models import SearchHit
from app.rag.chunker import chunk_document, chunk_fixed_size
from app.rag.extractors import (
    SUPPORTED_EXTENSIONS,
    extract_csv_bytes,
    extract_docx_bytes,
    extract_text_from_bytes,
    extract_text_from_path,
)
from app.rag.pipeline import ChatPipeline
from app.rag.preprocessing import jaccard_similarity, lexical_overlap_score, preprocess, tokenize
from app.rag.reranker import DEFAULT_WEIGHTS, RLAdaptiveReranker


def _make_sample_docx_bytes(title: str, body: str) -> bytes:
    buf = BytesIO()
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>{title}</w:t></w:r></w:p>'
        f"<w:p><w:r><w:t>{body}</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def test_nlp_preprocessing_pipeline() -> None:
    raw = "<b>Bagaimana</b> cara mencegah **SQL Injection** di [OWASP](https://owasp.org) A05:2025?"
    res = preprocess(raw)
    assert "<b>" not in res.cleaned
    assert res.case_folded == res.cleaned.lower()
    assert "sql" in res.filtered_tokens
    assert "injection" in res.filtered_tokens
    assert "a05:2025" in res.filtered_tokens
    assert "bagaimana" not in res.filtered_tokens
    assert lexical_overlap_score("mencegah SQL Injection", "SQL Injection Prevention Guide") >= 0.5
    assert jaccard_similarity("SQL Injection OWASP", "SQL Injection OWASP") == 1.0
    assert tokenize("Argon2id & CVE-2026-21401", remove_stopwords=True) == ["argon2id", "cve-2026-21401"]


def test_multi_format_extractors_support_docx_and_csv() -> None:
    assert {".pdf", ".docx", ".txt", ".md", ".csv"}.issubset(SUPPORTED_EXTENSIONS)

    docx_bytes = _make_sample_docx_bytes(
        "Laporan Keamanan Siber",
        "Gunakan Argon2id untuk penyimpanan kata sandi dan aktifkan MFA tahan phishing.",
    )
    extracted_docx = extract_docx_bytes(docx_bytes)
    assert "# Laporan Keamanan Siber" in extracted_docx
    assert "Argon2id" in extracted_docx

    csv_bytes = (
        b"title,severity,mitigation\n"
        b"Celah SQL Injection,Kritis,Gunakan parameterized query dan validasi allow-list.\n"
    )
    extracted_csv = extract_csv_bytes(csv_bytes, title="Insiden Siber")
    assert "## Celah SQL Injection" in extracted_csv
    assert "parameterized query" in extracted_csv
    assert "parameterized query" in extract_text_from_bytes("insiden.csv", csv_bytes)


def test_dual_chunking_strategies_fixed_vs_recursive() -> None:
    doc = (
        "# OWASP Top 10:2025\n\n"
        "## A01 Broken Access Control\n\n"
        + ("Terapkan prinsip deny by default pada server. " * 25)
        + "\n\n## A05 Injection\n\n"
        + ("Gunakan parameterized query untuk mencegah SQL Injection. " * 25)
    )
    fixed = chunk_document(doc, strategy="fixed", max_chars=400, overlap=60)
    recursive = chunk_document(doc, strategy="recursive", max_chars=400, overlap=60)
    assert len(fixed) >= 3
    assert len(recursive) >= 3
    assert fixed[0].heading == "Fixed Chunk #1"
    assert any("A01 Broken Access Control" in (c.heading or "") for c in recursive)
    assert any("A05 Injection" in (c.heading or "") for c in recursive)
    assert chunk_fixed_size("", max_chars=400) == []


def test_rl_reranker_ranks_relevant_hit_first_and_updates_weights() -> None:
    reranker = RLAdaptiveReranker(state_path=None, initial_weights=dict(DEFAULT_WEIGHTS))
    hits = [
        SearchHit(
            chunk_id="c_noise",
            doc_id="d_noise",
            source="owasp-cheatsheets",
            title="Logging Vocabulary",
            url=None,
            heading="General",
            text="Format logging JSON untuk audit sistem terpusat.",
            score=0.030,
        ),
        SearchHit(
            chunk_id="c_sql",
            doc_id="d_sql",
            source="owasp-cheatsheets",
            title="SQL Injection Prevention Cheat Sheet",
            url=None,
            heading="Parameterized Queries",
            text="Gunakan parameterized queries (prepared statements) untuk mencegah SQL Injection.",
            score=0.025,
        ),
    ]
    ranked, conf, sig = reranker.rerank(
        "Bagaimana mencegah SQL Injection?",
        hits,
        vector_scores={"c_noise": 0.78, "c_sql": 0.87},
    )
    assert ranked[0].chunk_id == "c_sql"
    assert conf > 0.4
    assert sig is not None

    before = dict(reranker.weights)
    update = reranker.update_from_feedback(
        query="Bagaimana mencegah SQL Injection?",
        helpful=True,
        signals=sig,
    )
    assert update["reward"] == 1.0
    assert update["total_feedback"] == 1
    assert abs(sum(update["weights"].values()) - 1.0) < 0.01
    assert update["weights"] != before


def test_strict_grounding_rejects_out_of_domain_questions() -> None:
    class DummyStore:
        def hybrid_search_with_scores(self, query, vector, limit=6, candidates=24):  # noqa: ANN001, ANN201
            return (
                [
                    SearchHit(
                        chunk_id="c1",
                        doc_id="owasp/a02",
                        source="owasp-top10",
                        title="A02:2025 Security Misconfiguration",
                        url=None,
                        heading="Overview",
                        text="Ensure secure default configuration and minimal attack surface.",
                        score=0.02,
                    )
                ],
                {"c1": 0.76},
            )

        def keyword_hits(self, query, limit=6):  # noqa: ANN001, ANN201
            return []

    class DummyEmbedder:
        is_loaded = True

        def encode_query(self, text: str) -> np.ndarray:
            return np.ones(4, dtype=np.float32)

    settings = SimpleNamespace(
        serverless=True,
        data_dir=None,
        chunk_size=900,
        chunk_overlap=120,
        chunk_strategy="recursive",
        retrieval_top_k=6,
        retrieval_candidates=12,
        strict_grounding=True,
        reranker_enabled=True,
        ood_vector_threshold=0.785,
        ood_combined_threshold=0.28,
        llm_api_key="",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_model="gemini-3.5-flash-lite",
        llm_temperature=0.2,
        llm_max_tokens=1200,
        llm_timeout=30.0,
    )
    pipeline = ChatPipeline(DummyStore(), DummyEmbedder(), settings)
    for ood_query in (
        "menu masakan hari ini?",
        "Bagaimana resep membuat rendang daging sapi khas Padang?",
        "siapa presiden indonesia sekarang?",
    ):
        res = asyncio.run(pipeline.answer(ood_query, []))
        assert res.mode == "refused", f"OOD tidak ditolak: {ood_query}"
        assert res.grounded is True
        assert res.citations == []
        assert "Out-of-Domain" in res.answer
        assert "di luar cakupan konteks dokumen" in res.answer


def test_api_supports_docx_csv_upload_and_evaluation_feedback_endpoints() -> None:
    class DummyStore:
        def stats(self) -> dict:
            return {"documents": 24, "chunks": 828, "sources": []}

        def hybrid_search_with_scores(self, query, vector, limit=6, candidates=24):  # noqa: ANN001, ANN201
            return (
                [
                    SearchHit(
                        chunk_id="c1",
                        doc_id="owasp/a01",
                        source="owasp-top10",
                        title="A01:2025 Broken Access Control",
                        url="https://owasp.org/Top10/",
                        heading="Prevention",
                        text="Enforce access control on server side with deny by default.",
                        score=0.032,
                    )
                ],
                {"c1": 0.87},
            )

        def keyword_hits(self, query, limit=6):  # noqa: ANN001, ANN201
            return []

    class DummyEmbedder:
        is_loaded = True

        def encode_query(self, text: str) -> np.ndarray:
            return np.ones(4, dtype=np.float32)

    settings = SimpleNamespace(
        serverless=True,
        data_dir=None,
        chunk_size=900,
        chunk_overlap=120,
        chunk_strategy="recursive",
        retrieval_top_k=6,
        retrieval_candidates=12,
        strict_grounding=True,
        reranker_enabled=True,
        ood_vector_threshold=0.785,
        ood_combined_threshold=0.28,
        llm_api_key="",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        llm_model="gemini-3.5-flash-lite",
        llm_temperature=0.2,
        llm_max_tokens=1200,
        llm_timeout=30.0,
        admin_token="rahasia",
        cron_secret="",
        source_list=["owasp-top10"],
        database_backend="memory",
        sync_interval_hours=24,
    )
    app = FastAPI()
    app.include_router(router)
    app.state.settings = settings
    app.state.store = DummyStore()
    app.state.embedder = DummyEmbedder()
    app.state.translator = None
    app.state.sync_manager = SimpleNamespace(status=lambda: {"running": False}, running=False)
    app.state.pipeline = ChatPipeline(app.state.store, app.state.embedder, settings)

    with TestClient(app) as client:
        # 1. Upload .docx
        docx_bytes = _make_sample_docx_bytes(
            "Jurnal Keamanan Siber",
            "Pembahasan lengkap A01:2025 Broken Access Control dan SQL Injection prevention " * 4,
        )
        r_docx = client.post(
            "/api/chat/document",
            files={
                "file": (
                    "jurnal.docx",
                    docx_bytes,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert r_docx.status_code == 200
        assert r_docx.json()["chunks"] >= 1

        # 2. Upload .csv
        csv_bytes = (
            b"title,category,summary\n"
            b"Insiden Ransomware,Ransomware,Strategi backup 3-2-1-1-0 dan pelaporan 3x24 jam UU PDP untuk pemulihan insiden siber.\n"
        )
        r_csv = client.post(
            "/api/chat/document",
            files={"file": ("berita.csv", csv_bytes, "text/csv")},
        )
        assert r_csv.status_code == 200
        assert r_csv.json()["chunks"] >= 1

        # 3. GET /api/evaluation
        r_eval = client.get("/api/evaluation")
        assert r_eval.status_code == 200
        eval_body = r_eval.json()
        assert eval_body["available"] is True
        assert len(eval_body["per_question_results"]) == 20
        assert len(eval_body["chunking_comparison"]) == 2
        assert len(eval_body["ablation_study"]) == 6

        # 4. POST /api/feedback (RL policy update)
        r_fb = client.post(
            "/api/feedback",
            json={
                "query": "Apa itu A01:2025 Broken Access Control?",
                "helpful": True,
                "citation_titles": ["A01:2025 Broken Access Control"],
            },
        )
        assert r_fb.status_code == 200
        fb_body = r_fb.json()
        assert fb_body["ok"] is True
        assert fb_body["reward"] == 1.0
        assert fb_body["total_feedback"] == 1


def test_uas_dataset_and_deliverables_exist_and_meet_thresholds() -> None:
    root = Path(__file__).resolve().parent.parent
    manifest = json.loads((root / "dataset" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["total_documents"] >= 20
    assert manifest["total_words"] >= 15_000
    assert {"pdf", "docx", "txt", "md", "csv"}.issubset(set(manifest["formats"].keys()))

    questions = json.loads((root / "dataset" / "eval_questions.json").read_text(encoding="utf-8"))
    assert len(questions) == 20
    assert sum(1 for q in questions if q["type"] == "single_hop") == 10
    assert sum(1 for q in questions if q["type"] == "multi_hop") == 5
    assert sum(1 for q in questions if q["type"] == "out_of_domain") == 5

    # Pastikan semua dokumen sumber di dataset/documents/ valid dan dapat diekstrak
    for doc_info in manifest["documents"]:
        text = extract_text_from_path(root / "dataset" / "documents" / doc_info["file"])
        assert len(text.split()) >= 100
