"""Fasad orkestrasi RAG (Retrieval-Augmented Generation) untuk proyek UAS CyberGuard.

Mengintegrasikan:
- Prapemrosesan teks NLP (`app.rag.preprocessing`)
- Hybrid Retrieval (Dense Vector `intfloat/multilingual-e5-small` + BM25 FTS5 + RRF)
- Re-ranking adaptif berbasis Reinforcement Learning (`app.rag.reranker.RLAdaptiveReranker`)
- Strict Grounding & Out-of-Domain Rejection Guard (`app.rag.pipeline.ChatPipeline`)
- Memori percakapan multi-turn (`history`)
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.config import Settings, get_settings
from app.db import init_db
from app.factory import build_embedder, build_store
from app.models import ChatAttachment, ChatMessage, ChatResponse, SearchHit
from app.rag.pipeline import ChatPipeline
from app.rag.preprocessing import preprocess
from app.rag.reranker import RLAdaptiveReranker
from app.rag.translator import Translator


class UASRagPipeline:
    """Antarmuka modular tingkat tinggi untuk menjalankan query & retrieval RAG."""

    def __init__(
        self,
        settings: Settings | None = None,
        db_path: str | Path | None = None,
        use_translator: bool = False,
    ) -> None:
        self.settings = settings or get_settings()
        if db_path is not None:
            init_db(db_path)
            from app.rag.store import Store

            self.store = Store(db_path)
        else:
            self.store = build_store(self.settings)

        self.embedder = build_embedder(self.settings)
        self.translator = (
            Translator(self.settings.translation_model, device=self.settings.embedding_device)
            if (use_translator and self.settings.translate_to_indonesian and not self.settings.serverless)
            else None
        )
        state_path = (
            self.settings.data_dir / "rl_reranker_state.json"
            if not self.settings.serverless
            else None
        )
        self.reranker = RLAdaptiveReranker(state_path=state_path)
        self.pipeline = ChatPipeline(
            store=self.store,
            embedder=self.embedder,
            settings=self.settings,
            translator=self.translator,
            reranker=self.reranker,
        )

    def inspect_preprocessing(self, text: str) -> dict:
        """Tampilkan output eksplisit tahapan prapemrosesan NLP untuk sebuah kueri."""
        prep = preprocess(text)
        return {
            "original": prep.original,
            "cleaned": prep.cleaned,
            "case_folded": prep.case_folded,
            "tokens": prep.tokens,
            "filtered_tokens": prep.filtered_tokens,
        }

    def retrieve(
        self,
        query: str,
        *,
        mode: str = "hybrid_rerank",
        top_k: int = 6,
        candidates: int = 24,
    ) -> tuple[list[SearchHit], dict[str, float]]:
        """Jalankan retrieval dengan mode terisolasi (untuk eksperimen & analisis ablasi).

        Mode yang didukung:
        - `none`          : Baseline tanpa RAG (mengembalikan daftar kosong)
        - `bm25`          : Pencarian kata kunci BM25 saja
        - `vector`        : Pencarian dense vector Transformer saja
        - `hybrid`        : Hybrid Search (BM25 + Dense Vector via RRF)
        - `hybrid_rerank` : Hybrid Search + Multi-signal / RL Re-ranking
        """
        if mode == "none":
            return [], {}
        if mode == "bm25":
            return self.store.keyword_hits(query, limit=top_k), {}

        vec = self.embedder.encode_query(query)
        vec_ranked = self.store.vector_search(vec, limit=candidates)
        vec_scores = {cid: score for cid, score in vec_ranked}

        if mode == "vector":
            top_ids = [cid for cid, _ in vec_ranked[:top_k]]
            hits = self.store.get_chunks_by_ids(top_ids)
            for hit in hits:
                hit.score = round(vec_scores.get(hit.chunk_id, 0.0), 4)
            return hits, vec_scores

        hits, vec_scores = self.store.hybrid_search_with_scores(
            query, vec, limit=max(top_k * 3, 12), candidates=candidates
        )
        if mode == "hybrid":
            return hits[:top_k], vec_scores

        if mode == "hybrid_rerank":
            reranked, _conf, _sig = self.reranker.rerank(query, hits, vector_scores=vec_scores)
            return reranked[:top_k], vec_scores

        raise ValueError(f"Mode retrieval tidak dikenal: {mode!r}")

    async def ask_async(
        self,
        question: str,
        *,
        history: list[ChatMessage] | None = None,
        attachments: list[ChatAttachment] | None = None,
        strict_grounding: bool = True,
        use_reranker: bool = True,
    ) -> ChatResponse:
        return await self.pipeline.answer(
            message=question,
            history=history or [],
            attachments=attachments,
            strict_grounding=strict_grounding,
            use_reranker=use_reranker,
        )

    def ask(
        self,
        question: str,
        *,
        history: list[ChatMessage] | None = None,
        attachments: list[ChatAttachment] | None = None,
        strict_grounding: bool = True,
        use_reranker: bool = True,
    ) -> ChatResponse:
        return asyncio.run(
            self.ask_async(
                question,
                history=history,
                attachments=attachments,
                strict_grounding=strict_grounding,
                use_reranker=use_reranker,
            )
        )

    def feedback(self, query: str, helpful: bool, comment: str = "") -> dict:
        return self.pipeline.record_feedback(query=query, helpful=helpful, comment=comment)
