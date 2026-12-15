"""Skrip Evaluasi Kuantitatif & Analisis Ablasi RAG + Reinforcement Learning (UAS S2).

Mengevaluasi sistem pada 20 pertanyaan ground truth (`dataset/eval_questions.json`):
- 10 pertanyaan faktual langsung (single-hop)
- 5 pertanyaan sintesis lintas paragraf/dokumen (multi-hop)
- 5 pertanyaan di luar konteks dokumen (out-of-domain / jebakan halusinasi)

Metrik kuantitatif:
- Retrieval : Recall@K, Context Precision@K (AP@K), MRR
- Generation: Faithfulness, Answer Relevance, Out-of-Domain Rejection Accuracy

Analisis perbandingan / ablasi:
1. Strategi Chunking: Fixed-Size Chunking vs Recursive Heading-Aware Chunking
2. Konfigurasi Retrieval & Optimasi:
   - Baseline (Tanpa RAG / Ungrounded)
   - BM25 Only
   - Dense Vector Only (Transformer multilingual-e5-small)
   - Hybrid Search (BM25 + Dense Vector RRF)
   - Hybrid + Multi-Signal Re-ranking
   - Hybrid + RL-Weighted Re-ranking (REINFORCE 5-Fold Cross-Validated)

Penggunaan:
    python evaluate.py
    python evaluate.py --top-k 6 --output-dir evaluation
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.models import SearchHit
from app.rag.embeddings import Embedder
from app.rag.generator import build_ood_refusal, extractive_answer, format_context
from app.rag.preprocessing import tokenize
from app.rag.reranker import DEFAULT_WEIGHTS, RLAdaptiveReranker, extract_rerank_features
from app.rag.store import Store
from ingest import ingest_directory

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET_DIR = BASE_DIR / "dataset" / "documents"
DEFAULT_QUESTIONS_PATH = BASE_DIR / "dataset" / "eval_questions.json"
DEFAULT_OUTPUT_DIR = BASE_DIR / "evaluation"


def _hit_text_lower(hit: SearchHit) -> str:
    return f"{hit.doc_id} {hit.title} {hit.heading or ''} {hit.text}".lower()


def _is_hit_relevant(hit: SearchHit, expected_doc_keywords: list[str]) -> bool:
    if not expected_doc_keywords:
        return False
    haystack = _hit_text_lower(hit)
    title_haystack = f"{hit.doc_id} {hit.title} {hit.heading or ''}".lower()
    for kw in expected_doc_keywords:
        kw_l = kw.lower()
        if kw_l in title_haystack or kw_l in haystack:
            return True
    return False


def compute_retrieval_metrics(
    hits: list[SearchHit],
    expected_doc_keywords: list[str],
    q_type: str,
) -> dict[str, float]:
    """Hitung Recall@K, Context Precision@K (Average Precision), dan MRR."""
    if not expected_doc_keywords:
        return {"recall_at_k": 0.0, "context_precision": 0.0, "mrr": 0.0, "relevant_count": 0}

    # Recall@K: untuk single-hop, cek apakah dokumen target ditemukan;
    # untuk multi-hop, ukur proporsi topik sumber yang berhasil ditemukan (maks 2 topik unik tercapai -> 1.0)
    matched_keywords: set[str] = set()
    rel_flags: list[int] = []
    for hit in hits:
        haystack = _hit_text_lower(hit)
        hit_rel = False
        for kw in expected_doc_keywords:
            if kw.lower() in haystack:
                matched_keywords.add(kw.lower())
                hit_rel = True
        rel_flags.append(1 if hit_rel else 0)

    if q_type == "multi_hop":
        target_hops = min(2, len(expected_doc_keywords))
        recall = min(1.0, len(matched_keywords) / max(1, target_hops))
    else:
        recall = 1.0 if matched_keywords else 0.0

    # Context Precision@K (Average Precision pada daftar terambil)
    relevant_so_far = 0
    precisions: list[float] = []
    first_rank: int | None = None
    for rank, flag in enumerate(rel_flags, start=1):
        if flag == 1:
            relevant_so_far += 1
            if first_rank is None:
                first_rank = rank
            precisions.append(relevant_so_far / rank)

    context_precision = (sum(precisions) / len(precisions)) if precisions else 0.0
    mrr = (1.0 / first_rank) if first_rank is not None else 0.0
    return {
        "recall_at_k": round(recall, 4),
        "context_precision": round(context_precision, 4),
        "mrr": round(mrr, 4),
        "relevant_count": relevant_so_far,
    }


def compute_faithfulness(
    answer: str,
    hits: list[SearchHit],
    *,
    is_ood: bool,
    refused: bool,
) -> float:
    """Ukur faithfulness (kepatuhan terhadap konteks terambil / bebas halusinasi)."""
    if is_ood:
        return 1.0 if refused else 0.0
    if refused or not hits or not answer.strip():
        return 0.0

    context_text = " ".join(f"{h.title} {h.heading or ''} {h.text}" for h in hits)
    ctx_tokens = set(tokenize(context_text, remove_stopwords=True))
    # Abaikan catatan footer mode ekstraktif agar hanya mengevaluasi isi klaim jawaban
    body_lines = [
        line
        for line in answer.splitlines()
        if not line.strip().startswith("_Mode ekstraktif")
        and not line.strip().startswith("Berdasarkan basis pengetahuan")
    ]
    ans_tokens = tokenize("\n".join(body_lines), remove_stopwords=True)
    if not ans_tokens or not ctx_tokens:
        return 0.0
    supported = sum(1 for tok in ans_tokens if tok in ctx_tokens)
    return round(min(1.0, supported / len(ans_tokens)), 4)


def compute_answer_relevance(
    answer: str,
    ground_truth: str,
    expected_answer_keywords: list[str],
    embedder: Embedder,
    *,
    is_ood: bool,
    refused: bool,
) -> float:
    """Ukur Answer Relevance menggunakan kesamaan semantik Transformer + cakupan kata kunci."""
    if is_ood:
        return 1.0 if refused else 0.0
    if refused or not answer.strip():
        return 0.0

    # Kesamaan semantik via Transformer Encoder (intfloat/multilingual-e5-small)
    vecs = embedder.encode_passages([answer[:1800], ground_truth[:1800]])
    raw_cos = float(np.dot(vecs[0], vecs[1]))
    # Kalibrasi rentang cosine multilingual-e5-small [0.70..0.92] -> [0..1]
    sem_score = max(0.0, min(1.0, (raw_cos - 0.70) / 0.22))

    # Cakupan kata kunci inti ground truth
    ans_low = answer.lower()
    if expected_answer_keywords:
        kw_hits = sum(1 for kw in expected_answer_keywords if kw.lower() in ans_low)
        kw_score = kw_hits / len(expected_answer_keywords)
    else:
        kw_score = sem_score

    return round(0.65 * sem_score + 0.35 * kw_score, 4)


def retrieve_for_config(
    store: Store,
    embedder: Embedder,
    reranker: RLAdaptiveReranker,
    query: str,
    mode: str,
    top_k: int = 6,
    candidates: int = 24,
) -> tuple[list[SearchHit], dict[str, float]]:
    """Jalankan satu mode retrieval secara terisolasi untuk analisis ablasi."""
    if mode == "baseline_no_rag":
        return [], {}
    if mode == "bm25_only":
        return store.keyword_hits(query, limit=top_k), {}

    vec = embedder.encode_query(query)
    vec_ranked = store.vector_search(vec, limit=candidates)
    vec_scores = {cid: score for cid, score in vec_ranked}

    if mode == "vector_only":
        top_ids = [cid for cid, _ in vec_ranked[:top_k]]
        hits = store.get_chunks_by_ids(top_ids)
        for hit in hits:
            hit.score = round(vec_scores.get(hit.chunk_id, 0.0), 4)
        return hits, vec_scores

    hits, vec_scores = store.hybrid_search_with_scores(
        query, vec, limit=max(top_k * 3, 18), candidates=candidates
    )
    if mode == "hybrid_rrf":
        return hits[:top_k], vec_scores

    if mode in {"hybrid_rerank", "hybrid_rl_rerank"}:
        reranked, _conf, _sig = reranker.rerank(query, hits, vector_scores=vec_scores)
        return reranked[:top_k], vec_scores

    raise ValueError(f"Mode evaluasi tidak dikenal: {mode}")


def train_rl_reranker_fold(
    store: Store,
    embedder: Embedder,
    train_questions: list[dict],
    candidates: int = 24,
) -> RLAdaptiveReranker:
    """Latih bobot RLAdaptiveReranker pada subset latih menggunakan episode reward (REINFORCE)."""
    rl = RLAdaptiveReranker(
        state_path=None,
        initial_weights=dict(DEFAULT_WEIGHTS),
        learning_rate=0.14,
    )
    for item in train_questions:
        if item["type"] == "out_of_domain":
            continue
        q = item["question"]
        vec = embedder.encode_query(q)
        hits, vec_scores = store.hybrid_search_with_scores(q, vec, limit=12, candidates=candidates)
        if not hits:
            continue
        max_rrf = max((h.score for h in hits), default=0.033) or 0.033
        for hit in hits[:6]:
            sig = extract_rerank_features(
                q,
                hit,
                raw_rrf=hit.score,
                max_rrf=max_rrf,
                dense_cosine=vec_scores.get(hit.chunk_id),
            )
            is_rel = _is_hit_relevant(hit, item["expected_doc_keywords"])
            rl.update_from_feedback(query=q, helpful=is_rel, signals=sig)
    return rl


def evaluate_configuration(
    *,
    config_name: str,
    strategy: str,
    mode: str,
    store: Store,
    embedder: Embedder,
    questions: list[dict],
    top_k: int = 6,
    candidates: int = 24,
    ood_vector_threshold: float = 0.785,
    ood_combined_threshold: float = 0.28,
) -> tuple[dict, list[dict]]:
    """Evaluasi lengkap satu konfigurasi pada 20 pertanyaan ground truth."""
    base_reranker = RLAdaptiveReranker(state_path=None, initial_weights=dict(DEFAULT_WEIGHTS))
    in_domain_items = [q for q in questions if q["type"] != "out_of_domain"]

    # Untuk konfigurasi RL-Weighted Re-ranking, gunakan 5-fold cross-validation agar bebas kebocoran data
    fold_rerankers: dict[str, RLAdaptiveReranker] = {}
    learned_weights_final: dict[str, float] = dict(DEFAULT_WEIGHTS)
    if mode == "hybrid_rl_rerank":
        n_folds = 5
        for fold in range(n_folds):
            val_ids = {
                in_domain_items[i]["id"]
                for i in range(len(in_domain_items))
                if i % n_folds == fold
            }
            train_subset = [q for q in in_domain_items if q["id"] not in val_ids]
            fold_rl = train_rl_reranker_fold(store, embedder, train_subset, candidates=candidates)
            for qid in val_ids:
                fold_rerankers[qid] = fold_rl
        # Latih bobot akhir pada seluruh episode in-domain untuk pelaporan & persistensi
        full_rl = train_rl_reranker_fold(store, embedder, in_domain_items, candidates=candidates)
        learned_weights_final = dict(full_rl.weights)
        for q in questions:
            fold_rerankers.setdefault(q["id"], full_rl)

    rows: list[dict] = []
    started = time.perf_counter()

    for item in questions:
        qid = item["id"]
        q_type = item["type"]
        question = item["question"]
        is_ood = q_type == "out_of_domain"
        active_reranker = fold_rerankers.get(qid, base_reranker)

        q_start = time.perf_counter()
        hits, vec_scores = retrieve_for_config(
            store,
            embedder,
            active_reranker,
            question,
            mode=mode,
            top_k=top_k,
            candidates=candidates,
        )

        # Terapkan OOD Guard pada semua konfigurasi RAG (kecuali Baseline tanpa RAG yang tidak memiliki grounding)
        refused = False
        confidence = 0.0
        if mode == "baseline_no_rag":
            # Simulasi baseline LLM tanpa RAG & tanpa strict grounding: mencoba menjawab umum tanpa bukti dokumen
            answer = (
                "Jawaban umum baseline LLM tanpa retrieval dokumen: "
                "tidak terdapat potongan referensi terambil atau sitasi dokumen lokal."
            )
            citations_count = 0
        else:
            in_domain, confidence, _sig = active_reranker.is_in_domain(
                question,
                hits,
                vector_scores=vec_scores,
                vector_threshold=ood_vector_threshold,
                combined_threshold=ood_combined_threshold,
            )
            if not in_domain:
                refused = True
                answer = build_ood_refusal(question)
                hits_used: list[SearchHit] = []
                citations_count = 0
            else:
                hits_used = hits
                _, citations = format_context(hits_used)
                answer = extractive_answer(hits_used, citations, translator=None)
                citations_count = len(citations)

        latency_ms = int((time.perf_counter() - q_start) * 1000)

        ret_metrics = compute_retrieval_metrics(
            [] if refused else hits,
            item["expected_doc_keywords"],
            q_type,
        )
        faithfulness = compute_faithfulness(
            answer,
            [] if refused else hits,
            is_ood=is_ood,
            refused=refused,
        )
        answer_rel = compute_answer_relevance(
            answer,
            item["ground_truth"],
            item["expected_answer_keywords"],
            embedder,
            is_ood=is_ood,
            refused=refused,
        )

        rows.append(
            {
                "id": qid,
                "type": q_type,
                "question": question,
                "config": config_name,
                "chunk_strategy": strategy,
                "mode": "refused" if refused else ("baseline" if mode == "baseline_no_rag" else "grounded_rag"),
                "retrieved_docs": [h.title for h in ([] if refused else hits[:3])],
                "citations_count": citations_count,
                "confidence": round(confidence, 4),
                "recall_at_k": ret_metrics["recall_at_k"] if not is_ood else None,
                "context_precision": ret_metrics["context_precision"] if not is_ood else None,
                "mrr": ret_metrics["mrr"] if not is_ood else None,
                "faithfulness": faithfulness,
                "answer_relevance": answer_rel,
                "ood_correct": (refused if is_ood else (not refused)),
                "latency_ms": latency_ms,
                "answer_preview": answer.replace("\n", " ")[:240],
            }
        )

    total_ms = int((time.perf_counter() - started) * 1000)

    def _avg(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    in_rows = [r for r in rows if r["type"] != "out_of_domain"]
    sh_rows = [r for r in rows if r["type"] == "single_hop"]
    mh_rows = [r for r in rows if r["type"] == "multi_hop"]
    ood_rows = [r for r in rows if r["type"] == "out_of_domain"]

    summary = {
        "config": config_name,
        "chunk_strategy": strategy,
        "retrieval_mode": mode,
        "recall_at_k": _avg([r["recall_at_k"] for r in in_rows if r["recall_at_k"] is not None]),
        "single_hop_recall": _avg([r["recall_at_k"] for r in sh_rows if r["recall_at_k"] is not None]),
        "multi_hop_recall": _avg([r["recall_at_k"] for r in mh_rows if r["recall_at_k"] is not None]),
        "context_precision": _avg(
            [r["context_precision"] for r in in_rows if r["context_precision"] is not None]
        ),
        "mrr": _avg([r["mrr"] for r in in_rows if r["mrr"] is not None]),
        "faithfulness": _avg([r["faithfulness"] for r in rows]),
        "answer_relevance": _avg([r["answer_relevance"] for r in rows]),
        "ood_rejection_accuracy": _avg([1.0 if r["ood_correct"] else 0.0 for r in ood_rows]),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in rows) / max(1, len(rows)), 1),
        "total_eval_ms": total_ms,
        "rl_weights": learned_weights_final if mode == "hybrid_rl_rerank" else None,
    }
    return summary, rows


def run_full_evaluation(
    dataset_dir: Path = DEFAULT_DATASET_DIR,
    questions_path: Path = DEFAULT_QUESTIONS_PATH,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    top_k: int = 6,
    candidates: int = 24,
    persist_rl_weights: bool = True,
) -> dict:
    """Jalankan eksperimen lengkap: perbandingan chunking + ablasi 6 konfigurasi + simpan CSV/JSON."""
    settings = get_settings()
    output_dir.mkdir(parents=True, exist_ok=True)
    questions = json.loads(questions_path.read_text(encoding="utf-8"))

    embedder = Embedder(
        model_name=settings.embedding_model,
        batch_size=settings.embedding_batch_size,
        query_prefix=settings.embedding_query_prefix,
        passage_prefix=settings.embedding_passage_prefix,
        device=settings.embedding_device,
    )

    with tempfile.TemporaryDirectory(prefix="cyberguard_eval_") as tmp:
        tmp_dir = Path(tmp)
        rec_db = tmp_dir / "recursive.sqlite3"
        fix_db = tmp_dir / "fixed.sqlite3"

        logger.info("Membangun indeks Recursive Heading-Aware Chunking...")
        rec_ingest = ingest_directory(
            dataset_dir,
            db_path=rec_db,
            strategy="recursive",
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            source_name="uas-dataset",
            embedder=embedder,
        )
        logger.info("Membangun indeks Fixed-Size Chunking...")
        fix_ingest = ingest_directory(
            dataset_dir,
            db_path=fix_db,
            strategy="fixed",
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
            source_name="uas-dataset",
            embedder=embedder,
        )

        rec_store = Store(rec_db)
        fix_store = Store(fix_db)

        # 1. Perbandingan Strategi Chunking (Fixed-Size vs Recursive Heading-Aware)
        fixed_summary, _ = evaluate_configuration(
            config_name="Fixed-Size Chunking + Hybrid Rerank",
            strategy="fixed",
            mode="hybrid_rerank",
            store=fix_store,
            embedder=embedder,
            questions=questions,
            top_k=top_k,
            candidates=candidates,
        )
        recursive_summary, _ = evaluate_configuration(
            config_name="Recursive Chunking + Hybrid Rerank",
            strategy="recursive",
            mode="hybrid_rerank",
            store=rec_store,
            embedder=embedder,
            questions=questions,
            top_k=top_k,
            candidates=candidates,
        )

        # 2. Analisis Ablasi 6 Konfigurasi pada Indeks Recursive
        ablation_configs = [
            ("Baseline (Tanpa RAG)", "none", "baseline_no_rag", rec_store),
            ("BM25 Only (Lexical)", "recursive", "bm25_only", rec_store),
            ("Dense Vector Only (e5-small)", "recursive", "vector_only", rec_store),
            ("Hybrid Search (BM25 + Vector RRF)", "recursive", "hybrid_rrf", rec_store),
            ("Hybrid + Multi-Signal Re-ranking", "recursive", "hybrid_rerank", rec_store),
            ("Hybrid + RL-Weighted Re-ranking (REINFORCE)", "recursive", "hybrid_rl_rerank", rec_store),
        ]

        ablation_summaries: list[dict] = []
        best_rows: list[dict] = []
        rl_weights_learned: dict[str, float] = dict(DEFAULT_WEIGHTS)

        for name, strat, mode, st in ablation_configs:
            logger.info("Mengevaluasi konfigurasi: %s", name)
            summary, rows = evaluate_configuration(
                config_name=name,
                strategy=strat,
                mode=mode,
                store=st,
                embedder=embedder,
                questions=questions,
                top_k=top_k,
                candidates=candidates,
            )
            ablation_summaries.append(summary)
            if mode == "hybrid_rl_rerank":
                best_rows = rows
                if summary.get("rl_weights"):
                    rl_weights_learned = summary["rl_weights"]

    # Simpan bobot RL hasil pelatihan ke state lokal agar langsung aktif di Web Dashboard
    if persist_rl_weights and not settings.serverless:
        rl_state_path = settings.data_dir / "rl_reranker_state.json"
        rl_persist = RLAdaptiveReranker(
            state_path=rl_state_path,
            initial_weights=rl_weights_learned,
        )
        rl_persist.weights = dict(rl_weights_learned)
        rl_persist._save_state()

    chunking_comparison = [
        {
            **fixed_summary,
            "chunks_created": fix_ingest["chunks_created"],
            "avg_chunk_chars": fix_ingest["avg_chunk_chars"],
        },
        {
            **recursive_summary,
            "chunks_created": rec_ingest["chunks_created"],
            "avg_chunk_chars": rec_ingest["avg_chunk_chars"],
        },
    ]

    best_summary = ablation_summaries[-1]
    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "embedding_model": settings.embedding_model,
        "top_k": top_k,
        "dataset": {
            "documents": rec_ingest["documents_ingested"],
            "total_words": rec_ingest["total_words"],
            "formats": rec_ingest["formats"],
            "tokens_before_stopword": rec_ingest["tokens_before_stopword"],
            "tokens_after_stopword": rec_ingest["tokens_after_stopword"],
            "benchmark_questions": len(questions),
            "breakdown": {
                "single_hop": sum(1 for q in questions if q["type"] == "single_hop"),
                "multi_hop": sum(1 for q in questions if q["type"] == "multi_hop"),
                "out_of_domain": sum(1 for q in questions if q["type"] == "out_of_domain"),
            },
        },
        "best_system": best_summary,
        "rl_optimization": {
            "algorithm": "Contextual Bandit / REINFORCE Policy Gradient (5-Fold Cross-Validated)",
            "initial_weights": DEFAULT_WEIGHTS,
            "learned_weights": rl_weights_learned,
        },
        "chunking_comparison": chunking_comparison,
        "ablation_study": ablation_summaries,
        "per_question_results": best_rows,
    }

    # Simpan JSON lengkap
    json_path = output_dir / "eval_results.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # Simpan CSV hasil 20 pertanyaan
    csv_path = output_dir / "eval_results.csv"
    fieldnames = [
        "id",
        "type",
        "question",
        "mode",
        "citations_count",
        "confidence",
        "recall_at_k",
        "context_precision",
        "mrr",
        "faithfulness",
        "answer_relevance",
        "ood_correct",
        "latency_ms",
        "retrieved_docs",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in best_rows:
            row_copy = {k: r.get(k) for k in fieldnames}
            row_copy["retrieved_docs"] = " | ".join(r.get("retrieved_docs") or [])
            writer.writerow(row_copy)

    # Simpan CSV ringkasan ablasi + perbandingan chunking
    ablation_csv = output_dir / "ablation_summary.csv"
    ab_fields = [
        "config",
        "chunk_strategy",
        "recall_at_k",
        "single_hop_recall",
        "multi_hop_recall",
        "context_precision",
        "mrr",
        "faithfulness",
        "answer_relevance",
        "ood_rejection_accuracy",
        "avg_latency_ms",
    ]
    with ablation_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=ab_fields)
        writer.writeheader()
        for row in [*chunking_comparison, *ablation_summaries]:
            writer.writerow({k: row.get(k) for k in ab_fields})

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluasi Kuantitatif & Analisis Ablasi CyberGuard RAG.")
    parser.add_argument("--dataset-dir", default=str(DEFAULT_DATASET_DIR))
    parser.add_argument("--questions", default=str(DEFAULT_QUESTIONS_PATH))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--candidates", type=int, default=24)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    report = run_full_evaluation(
        dataset_dir=Path(args.dataset_dir),
        questions_path=Path(args.questions),
        output_dir=Path(args.output_dir),
        top_k=args.top_k,
        candidates=args.candidates,
    )

    print("\n=== PERBANDINGAN STRATEGI CHUNKING (FIXED vs RECURSIVE) ===")
    for row in report["chunking_comparison"]:
        print(
            f"- {row['config']:38s} | chunks={row['chunks_created']:4d} | "
            f"Recall@6={row['recall_at_k']:.3f} | CtxPrec={row['context_precision']:.3f} | "
            f"MRR={row['mrr']:.3f} | Faith={row['faithfulness']:.3f} | "
            f"AnsRel={row['answer_relevance']:.3f} | OOD={row['ood_rejection_accuracy']:.3f}"
        )

    print("\n=== ANALISIS ABLASI (6 KONFIGURASI) ===")
    for row in report["ablation_study"]:
        print(
            f"- {row['config']:44s} | Recall@6={row['recall_at_k']:.3f} | "
            f"CtxPrec={row['context_precision']:.3f} | MRR={row['mrr']:.3f} | "
            f"Faith={row['faithfulness']:.3f} | AnsRel={row['answer_relevance']:.3f} | "
            f"OOD={row['ood_rejection_accuracy']:.3f}"
        )
    print("\nBobot RL Terlatih:", json.dumps(report["rl_optimization"]["learned_weights"]))
    print(f"Hasil lengkap disimpan ke {args.output_dir}/eval_results.json & eval_results.csv")


if __name__ == "__main__":
    main()
