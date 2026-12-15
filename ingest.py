"""Modul ingestion multi-format (PDF, DOCX, TXT, MD, CSV) untuk CyberGuard RAG.

Menjalankan tahapan:
1. Ekstraksi teks multi-format (`.pdf`, `.docx`, `.txt`, `.md`, `.csv`)
2. Prapemrosesan NLP (case folding, cleaning, tokenizing, stopword stats)
3. Chunking dengan strategi yang dapat dipilih (`recursive` vs `fixed`)
4. Pembuatan embedding Transformer (`intfloat/multilingual-e5-small`)
5. Penyimpanan ke Vector Database + indeks BM25 (SQLite FTS5)

Contoh penggunaan:
    python ingest.py --input-dir dataset/documents --strategy recursive
    python ingest.py --input-dir dataset/documents --strategy fixed --db data/fixed_index.sqlite3
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.db import init_db
from app.models import SourceDoc
from app.rag.chunker import chunk_document, embedding_text
from app.rag.embeddings import Embedder
from app.rag.extractors import SUPPORTED_EXTENSIONS, extract_text_from_path
from app.rag.preprocessing import preprocess
from app.rag.store import Store

logger = logging.getLogger(__name__)


def discover_documents(input_dir: Path) -> list[Path]:
    """Temukan semua file dataset yang didukung di dalam direktori."""
    if not input_dir.exists():
        raise FileNotFoundError(f"Direktori dataset tidak ditemukan: {input_dir}")
    files = [
        p
        for p in sorted(input_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return files


def ingest_directory(
    input_dir: str | Path,
    db_path: str | Path | None = None,
    *,
    strategy: str = "recursive",
    chunk_size: int = 900,
    chunk_overlap: int = 120,
    source_name: str = "uas-dataset",
    embedder: Embedder | None = None,
) -> dict:
    """Ekstrak, praproses, potong, embed, dan simpan dokumen lokal ke vector store."""
    settings = get_settings()
    target_db = Path(db_path) if db_path else settings.db_path
    init_db(target_db)
    store = Store(target_db)

    own_embedder = embedder is None
    if embedder is None:
        embedder = Embedder(
            model_name=settings.embedding_model,
            batch_size=settings.embedding_batch_size,
            query_prefix=settings.embedding_query_prefix,
            passage_prefix=settings.embedding_passage_prefix,
            device=settings.embedding_device,
        )

    files = discover_documents(Path(input_dir))
    if not files:
        raise RuntimeError(f"Tidak ditemukan dokumen yang didukung di {input_dir}")

    docs_with_chunks: list[tuple[SourceDoc, list]] = []
    total_words = 0
    total_tokens_raw = 0
    total_tokens_filtered = 0
    format_counts: dict[str, int] = {}

    for path in files:
        text = extract_text_from_path(path)
        if not text.strip():
            logger.warning("Melewati file kosong: %s", path.name)
            continue

        prep = preprocess(text)
        total_words += len(text.split())
        total_tokens_raw += len(prep.tokens)
        total_tokens_filtered += len(prep.filtered_tokens)
        ext = path.suffix.lower().lstrip(".")
        format_counts[ext] = format_counts.get(ext, 0) + 1

        chunks = chunk_document(
            text,
            strategy=strategy,
            max_chars=chunk_size,
            overlap=chunk_overlap,
        )
        if not chunks:
            continue

        rel_id = path.stem.lower()
        digest = hashlib.sha1(path.name.encode("utf-8")).hexdigest()[:8]
        title = path.stem.replace("_", " ").replace("-", " ").title()
        doc = SourceDoc(
            doc_id=f"{source_name}/{rel_id}-{digest}",
            source=source_name,
            title=title,
            url=f"file://{path.name}",
            content=text,
        )
        docs_with_chunks.append((doc, chunks))

    texts_to_embed: list[str] = []
    for doc, chunks in docs_with_chunks:
        for chunk in chunks:
            texts_to_embed.append(embedding_text(doc.title, chunk.heading, chunk.text))

    batch_size = max(16, min(settings.embedding_batch_size, 64))
    vectors_parts: list[np.ndarray] = []
    for start in range(0, len(texts_to_embed), batch_size):
        batch = texts_to_embed[start : start + batch_size]
        vectors_parts.append(embedder.encode_passages(batch))

    all_vectors = (
        np.vstack(vectors_parts) if vectors_parts else np.empty((0, settings.embedding_dim), dtype=np.float32)
    )

    entries = []
    offset = 0
    for doc, chunks in docs_with_chunks:
        count = len(chunks)
        entries.append((doc, chunks, all_vectors[offset : offset + count]))
        offset += count

    inserted_chunks = store.upsert_documents(entries)
    if all_vectors.size > 0:
        store.set_embedding_info(settings.embedding_model, int(all_vectors.shape[1]))
    store.record_source_state(source_name)
    store.set_meta("chunk_strategy", strategy)

    chunk_lengths = [len(c.text) for _, chunks in docs_with_chunks for c in chunks]
    avg_chunk_chars = round(sum(chunk_lengths) / len(chunk_lengths), 1) if chunk_lengths else 0.0

    _ = own_embedder
    return {
        "db_path": str(target_db),
        "source": source_name,
        "strategy": strategy,
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "documents_ingested": len(docs_with_chunks),
        "chunks_created": inserted_chunks,
        "avg_chunk_chars": avg_chunk_chars,
        "total_words": total_words,
        "tokens_before_stopword": total_tokens_raw,
        "tokens_after_stopword": total_tokens_filtered,
        "formats": format_counts,
        "embedding_model": settings.embedding_model,
        "embedding_dim": int(all_vectors.shape[1]) if all_vectors.size > 0 else 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pipeline ingestion & indexing multi-format untuk CyberGuard RAG."
    )
    parser.add_argument(
        "--input-dir",
        default="dataset/documents",
        help="Direktori berisi file .pdf, .docx, .txt, .md, .csv (default: dataset/documents)",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path SQLite vector store tujuan (default: data/cyberchat.sqlite3)",
    )
    parser.add_argument(
        "--strategy",
        choices=["recursive", "fixed"],
        default="recursive",
        help="Strategi chunking: recursive (heading-aware) atau fixed (fixed-size)",
    )
    parser.add_argument("--chunk-size", type=int, default=900, help="Ukuran maksimum chunk (karakter)")
    parser.add_argument("--chunk-overlap", type=int, default=120, help="Overlap antar chunk (karakter)")
    parser.add_argument(
        "--source",
        default="uas-dataset",
        help="Label nama sumber di basis pengetahuan (default: uas-dataset)",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    try:
        summary = ingest_directory(
            input_dir=args.input_dir,
            db_path=args.db,
            strategy=args.strategy,
            chunk_size=args.chunk_size,
            chunk_overlap=args.chunk_overlap,
            source_name=args.source,
        )
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    except Exception as exc:
        logger.exception("Ingestion gagal")
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
