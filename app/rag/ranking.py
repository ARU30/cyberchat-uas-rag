from __future__ import annotations

import numpy as np

from ..models import SearchHit


class HybridRanking:
    """Gabungan peringkat vektor + kata kunci dengan Reciprocal Rank Fusion."""

    def vector_search(self, query_vector: np.ndarray, limit: int = 24) -> list[tuple[str, float]]:
        raise NotImplementedError

    def bm25_search(self, query: str, limit: int = 24) -> list[tuple[str, float]]:
        raise NotImplementedError

    def get_chunks_by_ids(self, chunk_ids: list[str]) -> list[SearchHit]:
        raise NotImplementedError

    def hybrid_search_with_scores(
        self,
        query: str,
        query_vector: np.ndarray,
        limit: int = 6,
        candidates: int = 24,
    ) -> tuple[list[SearchHit], dict[str, float]]:
        vector_ranked = self.vector_search(query_vector, candidates)
        keyword_ranked = self.bm25_search(query, candidates)
        vector_scores = {chunk_id: score for chunk_id, score in vector_ranked}

        scores: dict[str, float] = {}
        for rank, (chunk_id, _score) in enumerate(vector_ranked):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (60 + rank + 1)
        for rank, (chunk_id, _score) in enumerate(keyword_ranked):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (60 + rank + 1)

        if not scores:
            return [], vector_scores

        ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit]
        hits = self.get_chunks_by_ids([chunk_id for chunk_id, _ in ordered])
        score_map = dict(ordered)
        for hit in hits:
            hit.score = score_map.get(hit.chunk_id, 0.0)
        return hits, vector_scores

    def hybrid_search(
        self,
        query: str,
        query_vector: np.ndarray,
        limit: int = 6,
        candidates: int = 24,
    ) -> list[SearchHit]:
        hits, _vector_scores = self.hybrid_search_with_scores(
            query,
            query_vector,
            limit=limit,
            candidates=candidates,
        )
        return hits

    def keyword_hits(self, query: str, limit: int = 6) -> list[SearchHit]:
        ranked = self.bm25_search(query, limit)
        if not ranked:
            return []
        hits = self.get_chunks_by_ids([chunk_id for chunk_id, _ in ranked])
        score_map = {chunk_id: score for chunk_id, score in ranked}
        for hit in hits:
            hit.score = score_map.get(hit.chunk_id, 0.0)
        order = {chunk_id: rank for rank, (chunk_id, _) in enumerate(ranked)}
        hits.sort(key=lambda hit: order.get(hit.chunk_id, 999))
        return hits
