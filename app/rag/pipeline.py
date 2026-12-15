from __future__ import annotations

import asyncio
import logging
import time

from ..config import Settings
from ..models import ChatAttachment, ChatMessage, ChatResponse, SearchHit
from .attachments import (
    build_upload_guide_answer,
    detect_owasp_topics,
    is_upload_intent,
    retrieve_attachment_hits,
)
from .embeddings import Embedder
from .generator import Generator, build_ood_refusal
from .news import is_news_intent
from .reranker import RerankSignals, RLAdaptiveReranker
from .store import Store
from .translator import Translator
from .utils import fts_tokens

logger = logging.getLogger(__name__)

# Kata umum yang tidak cukup spesifik untuk memicu penyisipan kutipan database OWASP
# ketika Google AI aktif menjawab pertanyaan umum.
_GENERIC_QUERY_WORDS = {
    "apa",
    "apakah",
    "adalah",
    "itu",
    "ini",
    "yang",
    "dan",
    "atau",
    "untuk",
    "dengan",
    "dari",
    "dalam",
    "pada",
    "ke",
    "di",
    "cara",
    "bagaimana",
    "gimana",
    "kenapa",
    "mengapa",
    "kapan",
    "dimana",
    "siapa",
    "jelaskan",
    "tolong",
    "bisa",
    "bisakah",
    "coba",
    "buat",
    "buatkan",
    "sebutkan",
    "berikan",
    "contoh",
    "langkah",
    "tips",
    "panduan",
    "tentang",
    "mengenai",
    "soal",
    "lebih",
    "detail",
    "lengkap",
    "mendalam",
    "jauh",
    "secara",
    "antara",
    "perbedaan",
    "beda",
    "bedanya",
    "fungsi",
    "kerja",
    "sistem",
    "data",
    "aplikasi",
    "web",
    "server",
    "jaringan",
    "keamanan",
    "siber",
    "cyber",
    "cybersecurity",
    "security",
    "aman",
    "mengamankan",
    "serangan",
    "ancaman",
    "risiko",
    "celah",
    "kerentanan",
    "mitigasi",
    "pencegahan",
    "mencegah",
    "proteksi",
    "pertahanan",
    "what",
    "how",
    "why",
    "when",
    "where",
    "explain",
    "describe",
    "the",
    "and",
    "for",
    "with",
    "from",
    "about",
    "into",
}


def diversify(hits: list[SearchHit], max_per_doc: int = 2) -> list[SearchHit]:
    result: list[SearchHit] = []
    counts: dict[str, int] = {}
    for hit in hits:
        if counts.get(hit.doc_id, 0) >= max_per_doc:
            continue
        counts[hit.doc_id] = counts.get(hit.doc_id, 0) + 1
        result.append(hit)
    return result


def filter_relevant_kb_hits(
    question: str,
    hits: list[SearchHit],
    max_hits: int = 3,
) -> list[SearchHit]:
    """Saat Google AI aktif, hanya sertakan referensi OWASP lokal bila benar-benar relevan."""
    if not hits or max_hits <= 0:
        return []

    raw_tokens = fts_tokens(question)
    specific_tokens = {
        tok for tok in raw_tokens if len(tok) >= 3 and tok not in _GENERIC_QUERY_WORDS
    }
    if not specific_tokens:
        return []

    explicitly_mentions_owasp = "owasp" in specific_tokens
    if explicitly_mentions_owasp:
        return hits[:max_hits]

    relevant: list[SearchHit] = []
    for hit in hits:
        title_tokens = set(fts_tokens(f"{hit.title} {hit.heading or ''}"))
        if specific_tokens & title_tokens:
            relevant.append(hit)
            if len(relevant) >= max_hits:
                break
            continue
        if len(specific_tokens) >= 2:
            body_tokens = set(fts_tokens(hit.text[:1000]))
            if len(specific_tokens & body_tokens) >= 2:
                relevant.append(hit)
                if len(relevant) >= max_hits:
                    break
    return relevant


class ChatPipeline:
    def __init__(
        self,
        store: Store,
        embedder: Embedder,
        settings: Settings,
        translator: Translator | None = None,
        reranker: RLAdaptiveReranker | None = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.settings = settings
        self.translator = translator
        self.generator = Generator(settings, translator)
        if reranker is not None:
            self.reranker = reranker
        else:
            is_serverless = bool(getattr(settings, "serverless", False))
            data_dir = getattr(settings, "data_dir", None)
            state_path = (data_dir / "rl_reranker_state.json") if (data_dir and not is_serverless) else None
            self.reranker = RLAdaptiveReranker(state_path=state_path)
        self._last_signals: dict[str, dict[str, float]] = {}

    def _retrieve_kb(
        self,
        question: str,
        limit: int,
        use_reranker: bool = True,
    ) -> tuple[list[SearchHit], dict[str, float], float, RerankSignals | None]:
        if limit <= 0:
            return [], {}, 0.0, None
        vector_scores: dict[str, float] = {}
        try:
            vector = self.embedder.encode_query(question)
            if hasattr(self.store, "hybrid_search_with_scores"):
                hits, vector_scores = self.store.hybrid_search_with_scores(
                    question,
                    vector,
                    limit=max(limit * 3, 12),
                    candidates=self.settings.retrieval_candidates,
                )
            else:
                hits = self.store.hybrid_search(
                    question,
                    vector,
                    limit=max(limit * 3, 12),
                    candidates=self.settings.retrieval_candidates,
                )
        except Exception:
            logger.exception("Retrieval hybrid gagal, memakai pencarian kata kunci")
            hits = self.store.keyword_hits(question, limit=max(limit * 2, 10))

        top_confidence = 0.0
        top_signals: RerankSignals | None = None
        if use_reranker and hits:
            hits, top_confidence, top_signals = self.reranker.rerank(
                question, hits, vector_scores=vector_scores
            )
        elif hits:
            top_confidence = round(float(hits[0].score or 0.0), 4)

        hits = diversify(hits)
        return hits[:limit], vector_scores, top_confidence, top_signals

    def _retrieve(
        self,
        question: str,
        attachments: list[ChatAttachment] | None = None,
        llm_active: bool = False,
        strict_grounding: bool = False,
        use_reranker: bool = True,
    ) -> tuple[list[SearchHit], list[str], dict[str, float], float, RerankSignals | None]:
        limit = self.settings.retrieval_top_k
        if not attachments:
            kb_hits, vector_scores, confidence, top_signals = self._retrieve_kb(
                question, limit, use_reranker=use_reranker
            )
            if llm_active and not strict_grounding:
                # Pada mode eksplorasi bebas (non-strict), saring dokumen OWASP yang kurang relevan.
                kb_hits = filter_relevant_kb_hits(question, kb_hits, max_hits=3)
            return kb_hits, [], vector_scores, confidence, top_signals

        attachment_limit = min(4, max(2, limit - 2))
        attachment_hits = retrieve_attachment_hits(
            attachments,
            question,
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
            limit=attachment_limit,
        )

        combined_text = "\n".join(att.content for att in attachments)
        owasp_topics = detect_owasp_topics(combined_text)

        kb_hits: list[SearchHit] = []
        vector_scores: dict[str, float] = {}
        confidence = 1.0
        top_signals: RerankSignals | None = None
        if owasp_topics or not llm_active or strict_grounding:
            kb_query = question
            if owasp_topics:
                kb_query = f"{question} OWASP Top 10 " + " ".join(owasp_topics[:4])
            kb_limit = 2 if llm_active else max(2, limit - len(attachment_hits))
            kb_hits, vector_scores, kb_conf, top_signals = self._retrieve_kb(
                kb_query, kb_limit, use_reranker=use_reranker
            )
            confidence = max(confidence, kb_conf)

        merged = attachment_hits + kb_hits
        return merged[: max(limit, len(attachment_hits) + 2)], owasp_topics, vector_scores, confidence, top_signals

    def record_feedback(self, query: str, helpful: bool, comment: str = "") -> dict:
        """Rekam umpan balik pengguna dan perbarui bobot RL reranker."""
        key = query.strip().lower()[:160]
        signals = self._last_signals.get(key)
        return self.reranker.update_from_feedback(
            query=query,
            helpful=helpful,
            signals=signals,
            comment=comment,
        )

    async def answer(
        self,
        message: str,
        history: list[ChatMessage],
        attachments: list[ChatAttachment] | None = None,
        llm_api_key: str | None = None,
        llm_model: str | None = None,
        strict_grounding: bool | None = None,
        use_reranker: bool | None = None,
    ) -> ChatResponse:
        started = time.perf_counter()
        chunk_strategy = str(getattr(self.settings, "chunk_strategy", "recursive"))
        effective_strict = (
            strict_grounding
            if strict_grounding is not None
            else bool(getattr(self.settings, "strict_grounding", False))
        )
        effective_reranker = (
            use_reranker
            if use_reranker is not None
            else bool(getattr(self.settings, "reranker_enabled", True))
        )

        if not attachments and is_upload_intent(message):
            elapsed = int((time.perf_counter() - started) * 1000)
            return ChatResponse(
                answer=build_upload_guide_answer(
                    serverless=self.settings.serverless,
                    message=message,
                ),
                citations=[],
                mode="guide",
                latency_ms=elapsed,
                retrieved=0,
                grounded=True,
                confidence=1.0,
                reranked=False,
                chunk_strategy=chunk_strategy,
            )

        llm_active = bool((llm_api_key or "").strip() or self.settings.llm_api_key)
        wants_live_news = llm_active and not attachments and not effective_strict and is_news_intent(message)
        if wants_live_news:
            hits, owasp_topics, vector_scores, confidence, top_signals = [], [], {}, 1.0, None
        else:
            hits, owasp_topics, vector_scores, confidence, top_signals = await asyncio.to_thread(
                self._retrieve,
                message,
                attachments,
                llm_active,
                effective_strict,
                effective_reranker,
            )

        if top_signals is not None:
            self._last_signals[message.strip().lower()[:160]] = top_signals.as_dict()
            if len(self._last_signals) > 100:
                oldest = next(iter(self._last_signals))
                self._last_signals.pop(oldest, None)

        # Out-of-domain guard pada mode Strict Grounded RAG (mencegah halusinasi)
        if effective_strict and not attachments:
            in_domain, ood_conf, _sig = self.reranker.is_in_domain(
                message,
                hits,
                vector_scores=vector_scores,
                vector_threshold=float(getattr(self.settings, "ood_vector_threshold", 0.785)),
                combined_threshold=float(getattr(self.settings, "ood_combined_threshold", 0.28)),
            )
            if not in_domain:
                elapsed = int((time.perf_counter() - started) * 1000)
                return ChatResponse(
                    answer=build_ood_refusal(message),
                    citations=[],
                    mode="refused",
                    latency_ms=elapsed,
                    retrieved=0,
                    grounded=True,
                    confidence=ood_conf,
                    reranked=effective_reranker,
                    chunk_strategy=chunk_strategy,
                )

        answer, citations, mode = await self.generator.answer(
            message,
            hits,
            history,
            owasp_topics=owasp_topics,
            llm_api_key=llm_api_key,
            llm_model=llm_model,
            use_news_search=wants_live_news,
            strict_grounding=effective_strict,
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        return ChatResponse(
            answer=answer,
            citations=citations,
            mode=mode,
            latency_ms=elapsed,
            retrieved=len(hits),
            grounded=effective_strict or bool(citations),
            confidence=confidence if hits else None,
            reranked=effective_reranker and bool(hits),
            chunk_strategy=chunk_strategy,
        )
