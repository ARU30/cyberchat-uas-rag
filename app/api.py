from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from pathlib import Path

from fastapi import APIRouter, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .config import BASE_DIR
from .models import (
    ChatRequest,
    ChatResponse,
    DocumentExtractResponse,
    FeedbackRequest,
    FeedbackResponse,
    SourceDoc,
    SyncRequest,
    UploadResponse,
)
from .rag.attachments import MAX_ATTACHMENT_CHARS, detect_owasp_topics
from .rag.chunker import chunk_document, chunk_markdown, embedding_text
from .rag.extractors import SUPPORTED_EXTENSIONS, extract_text_from_bytes
from .rag.multi_ai import (
    any_ai_configured,
    describe_ai_providers,
    enrich_news_digest_with_multi_ai,
)
from .rag.news import (
    MAX_NEWS_ITEMS,
    NEWS_CACHE,
    GeminiSearchError,
    _build_rss_only_digest,
    all_news_feeds,
    describe_search_error,
    fetch_live_rss_articles,
    fetch_news_digest,
    grounding_available,
    news_digest_to_markdown,
    resolve_news_model,
)
from .sources import REGISTRY, SOURCE_LABELS
from .sync import SyncBusy

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_BYTES_SERVERLESS = 4 * 1024 * 1024
ALLOWED_SUFFIXES = set(SUPPORTED_EXTENSIONS)


class DocumentsResponse(BaseModel):
    documents: list[dict]
    total: int


def _require_admin(request: Request, token: str | None) -> None:
    expected = request.app.state.settings.admin_token
    if not expected:
        raise HTTPException(
            status_code=403,
            detail="ADMIN_TOKEN belum diset di .env; endpoint admin dinonaktifkan.",
        )
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Token admin tidak valid.")


@router.get("/health")
def health(request: Request) -> dict:
    store = request.app.state.store
    settings = request.app.state.settings
    stats = store.stats()
    return {
        "status": "ok",
        "backend": settings.database_backend,
        "serverless": settings.serverless,
        "documents": stats["documents"],
        "chunks": stats["chunks"],
        "llm_configured": any_ai_configured(settings),
        "ai_providers": describe_ai_providers(settings),
        "embedding_loaded": request.app.state.embedder.is_loaded,
        "translation_enabled": request.app.state.translator is not None,
        "translation_loaded": bool(
            request.app.state.translator and request.app.state.translator.is_loaded
        ),
        "sync_running": request.app.state.sync_manager.running,
    }


@router.get("/stats")
def stats(request: Request) -> dict:
    settings = request.app.state.settings
    data = request.app.state.store.stats()
    data["sync"] = request.app.state.sync_manager.status()
    data["llm_configured"] = any_ai_configured(settings)
    data["llm_model"] = settings.llm_model if settings.llm_api_key else None
    data["llm_default_model"] = settings.llm_model
    data["ai_providers"] = describe_ai_providers(settings)
    data["embedding_ready"] = request.app.state.embedder.is_loaded
    data["translation_enabled"] = request.app.state.translator is not None
    data["translation_loaded"] = bool(
        request.app.state.translator and request.app.state.translator.is_loaded
    )
    data["source_labels"] = SOURCE_LABELS
    data["sync_interval_hours"] = settings.sync_interval_hours
    data["backend"] = settings.database_backend
    data["serverless"] = settings.serverless
    data["strict_grounding"] = bool(getattr(settings, "strict_grounding", True))
    data["chunk_strategy"] = str(getattr(settings, "chunk_strategy", "recursive"))
    pipeline = getattr(request.app.state, "pipeline", None)
    if pipeline is not None and hasattr(pipeline, "reranker"):
        data["rl_reranker"] = pipeline.reranker.status()
    data["max_upload_mb"] = (
        MAX_UPLOAD_BYTES_SERVERLESS if settings.serverless else MAX_UPLOAD_BYTES
    ) // (1024 * 1024)
    return data


@router.get("/documents", response_model=DocumentsResponse)
def documents(
    request: Request, source: str | None = None, limit: int = 50, offset: int = 0
) -> dict:
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    docs = request.app.state.store.list_documents(source=source, limit=limit, offset=offset)
    total = request.app.state.store.count_documents(source=source)
    return {"documents": docs, "total": total}


def _index_news_into_memory_store(request: Request, digest: dict) -> None:
    """Simpan hasil berita Gemini ke MemoryStore agar statistik & pencarian lokal terisi."""
    settings = request.app.state.settings
    if settings.database_backend != "memory":
        return
    store = request.app.state.store
    sources = digest.get("sources") or []
    default_url = sources[0]["url"] if sources else None
    entries = []
    for item in digest.get("items") or []:
        content = news_digest_to_markdown(item, sources)
        strategy = str(getattr(settings, "chunk_strategy", "recursive"))
        chunks = chunk_document(
            content,
            strategy=strategy,
            max_chars=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )
        if not chunks:
            continue
        doc = SourceDoc(
            doc_id=f"gemini-news/{item['id']}",
            source="gemini-news",
            title=item["title"],
            url=default_url,
            content=content,
        )
        entries.append((doc, chunks, [0.0] * len(chunks)))
    if entries:
        store.upsert_documents(entries)
        store.record_source_state("gemini-news")
        store.set_meta("last_sync_at", digest.get("generated_at") or "")


@router.get("/news")
async def cyber_news(
    request: Request,
    limit: int = 6,
    refresh: bool = False,
) -> dict:
    """Ambil ringkasan berita keamanan siber terkini via Gemini API + Google Search."""
    settings = request.app.state.settings
    limit = max(1, min(limit, MAX_NEWS_ITEMS))

    # Selalu gunakan API key & model yang tersimpan di konfigurasi server agar tidak bisa diubah klien.
    effective_key = (settings.llm_api_key or "").strip()
    effective_model = resolve_news_model(settings.llm_model)
    providers = describe_ai_providers(settings)
    has_any_ai = any_ai_configured(settings)

    if not grounding_available(effective_key, settings.llm_base_url) and not has_any_ai:
        return {
            "available": False,
            "reason": (
                "Layanan berita keamanan siber AI belum aktif karena "
                "GEMINI_API_KEY / OPENROUTER_API_KEY / DEEPSEEK_API_KEY / QWEN_API_KEY belum dikonfigurasi di server."
            ),
            "items": [],
            "sources": [],
            "model": effective_model,
            "ai_providers": [],
        }

    provider_sig = ",".join(f"{p['id']}:{p['configured']}" for p in providers)
    cache_key = NEWS_CACHE.key_for(
        effective_key or provider_sig,
        f"{effective_model}:{limit}:{provider_sig}",
    )
    if not refresh:
        cached = NEWS_CACHE.get(cache_key)
        if cached is not None:
            return {**cached, "cached": True}

    if grounding_available(effective_key, settings.llm_base_url):
        try:
            digest = await asyncio.to_thread(
                fetch_news_digest,
                effective_key,
                effective_model,
                limit,
            )
        except GeminiSearchError as exc:
            logger.warning("Gagal mengambil berita keamanan siber via Gemini: %s", exc)
            return {
                "available": False,
                "reason": describe_search_error(exc),
                "items": [],
                "sources": [],
                "model": effective_model,
                "ai_providers": [p["name"] for p in providers if p["configured"]],
            }
    else:
        articles = await asyncio.to_thread(
            fetch_live_rss_articles, limit, 4, all_news_feeds(settings.news_extra_feeds)
        )
        if not articles:
            return {
                "available": False,
                "reason": "Gagal memuat feed berita keamanan siber saat ini.",
                "items": [],
                "sources": [],
                "model": effective_model,
                "ai_providers": [p["name"] for p in providers if p["configured"]],
            }
        digest = _build_rss_only_digest(articles, limit)

    digest = await enrich_news_digest_with_multi_ai(digest, settings)
    NEWS_CACHE.set(cache_key, digest)
    _index_news_into_memory_store(request, digest)
    return {**digest, "cached": False}


async def _read_and_extract_upload(
    file: UploadFile,
    max_bytes: int,
    min_chars: int = 100,
) -> tuple[str, str]:
    filename = Path(file.filename or "dokumen").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=415,
            detail=f"Format tidak didukung. Gunakan: {', '.join(sorted(ALLOWED_SUFFIXES))}",
        )

    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Ukuran file maksimal {max_bytes // (1024 * 1024)} MB.",
        )

    def extract() -> str:
        return extract_text_from_bytes(filename, data)

    try:
        content = await asyncio.to_thread(extract)
    except Exception:
        logger.exception("Gagal mengekstrak file %s", filename)
        raise HTTPException(status_code=422, detail="File tidak dapat dibaca.") from None

    content = content.strip()
    if len(content) < min_chars:
        raise HTTPException(
            status_code=422,
            detail=f"Teks terlalu pendek atau kosong (minimal {min_chars} karakter).",
        )
    return filename, content


@router.post("/chat/document", response_model=DocumentExtractResponse)
async def extract_chat_document(
    request: Request,
    file: UploadFile = File(...),
) -> DocumentExtractResponse:
    """Ekstrak dokumen untuk lampiran sesi chat (tanpa ADMIN_TOKEN, stateless/aman di Vercel)."""
    settings = request.app.state.settings
    max_bytes = MAX_UPLOAD_BYTES_SERVERLESS if settings.serverless else MAX_UPLOAD_BYTES
    filename, content = await _read_and_extract_upload(file, max_bytes=max_bytes, min_chars=50)

    truncated = len(content) > MAX_ATTACHMENT_CHARS
    trimmed = content[:MAX_ATTACHMENT_CHARS] if truncated else content
    owasp_topics = detect_owasp_topics(trimmed)
    chunks = chunk_markdown(
        trimmed,
        max_chars=settings.chunk_size,
        overlap=settings.chunk_overlap,
    )
    if not chunks:
        raise HTTPException(status_code=422, detail="Dokumen tidak menghasilkan teks.")

    return DocumentExtractResponse(
        title=filename,
        content=trimmed,
        chunks=len(chunks),
        char_count=len(trimmed),
        truncated=truncated,
        owasp_topics=owasp_topics,
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
) -> ChatResponse:
    # Selalu gunakan API key & model dari konfigurasi server; abaikan override dari klien.
    try:
        return await request.app.state.pipeline.answer(
            payload.message,
            payload.history,
            payload.attachments,
            strict_grounding=payload.strict_grounding,
            use_reranker=payload.use_reranker,
        )
    except Exception:
        logger.exception("Gagal memproses pertanyaan")
        raise HTTPException(
            status_code=500,
            detail="Terjadi kesalahan saat memproses pertanyaan. Cek log server.",
        ) from None


@router.get("/evaluation")
def evaluation_report(request: Request) -> dict:
    """Kembalikan hasil evaluasi kuantitatif, ablasi RAG + RL, dan manifest dataset UAS."""
    eval_path = BASE_DIR / "evaluation" / "eval_results.json"
    manifest_path = BASE_DIR / "dataset" / "manifest.json"
    pipeline = getattr(request.app.state, "pipeline", None)
    rl_status = pipeline.reranker.status() if (pipeline and hasattr(pipeline, "reranker")) else None

    manifest = None
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("Gagal membaca manifest dataset")

    if not eval_path.exists():
        return {
            "available": False,
            "reason": "Hasil evaluasi belum dibuat. Jalankan `python evaluate.py` terlebih dahulu.",
            "rl_reranker": rl_status,
            "manifest": manifest,
        }

    try:
        report = json.loads(eval_path.read_text(encoding="utf-8"))
    except Exception:
        logger.exception("Gagal membaca hasil evaluasi")
        raise HTTPException(status_code=500, detail="File evaluasi tidak valid.") from None

    return {
        "available": True,
        **report,
        "rl_reranker": rl_status,
        "manifest": manifest,
    }


@router.get("/report/docx")
def download_report_docx() -> FileResponse:
    """Unduh Laporan Ilmiah UAS Format IEEE/ACM (.docx)."""
    report_path = BASE_DIR / "docs" / "Laporan_UAS_Chatbot_RAG_Keamanan_Siber_IEEE.docx"
    if not report_path.exists():
        raise HTTPException(status_code=404, detail="File laporan .docx belum tersedia.")
    return FileResponse(
        path=report_path,
        filename=report_path.name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@router.get("/dataset/zip")
def download_dataset_zip() -> FileResponse:
    """Unduh Paket Dataset 20 Jurnal Keamanan Siber + 20 Q&A Ground Truth (.zip)."""
    zip_path = BASE_DIR / "dataset" / "Dataset_20_Jurnal_Keamanan_Siber_UAS.zip"
    if not zip_path.exists():
        raise HTTPException(status_code=404, detail="Paket dataset .zip belum tersedia.")
    return FileResponse(
        path=zip_path,
        filename=zip_path.name,
        media_type="application/zip",
    )


@router.post("/feedback", response_model=FeedbackResponse)
def submit_feedback(payload: FeedbackRequest, request: Request) -> FeedbackResponse:
    """Terima umpan balik pengguna (thumbs up/down) untuk memperbarui bobot RL reranker."""
    pipeline = request.app.state.pipeline
    result = pipeline.record_feedback(
        query=payload.query,
        helpful=payload.helpful,
        comment=payload.comment,
    )
    return FeedbackResponse(
        ok=True,
        reward=result["reward"],
        weights=result["weights"],
        total_feedback=result["total_feedback"],
        positive_rate=result["positive_rate"],
    )


@router.get("/sync/status")
def sync_status(request: Request) -> dict:
    return request.app.state.sync_manager.status()


@router.post("/admin/sync", status_code=202)
async def trigger_sync(
    request: Request,
    payload: SyncRequest | None = None,
    x_admin_token: str | None = Header(default=None),
) -> dict:
    _require_admin(request, x_admin_token)
    manager = request.app.state.sync_manager
    if manager.running:
        raise HTTPException(status_code=409, detail="Sinkronisasi sedang berjalan.")

    sources = payload.sources if payload else None
    force = payload.force if payload else False
    if sources:
        unknown = [name for name in sources if name not in REGISTRY]
        if unknown:
            raise HTTPException(status_code=400, detail=f"Sumber tidak dikenal: {unknown}")

    if request.app.state.settings.serverless:
        # Fungsi serverless bisa dihentikan setelah response; jalankan sinkronisasi
        # secara sinkron agar tidak menggantung di latar belakang.
        try:
            result = await asyncio.to_thread(manager.run, sources, force)
        except SyncBusy as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except Exception:
            logger.exception("Sinkronisasi admin gagal")
            raise HTTPException(
                status_code=500,
                detail="Sinkronisasi gagal; cek log server.",
            ) from None
        return {
            "started": True,
            "completed": True,
            "sources": sources or request.app.state.settings.source_list,
            "result": result,
        }

    async def job() -> None:
        try:
            await asyncio.to_thread(manager.run, sources, force)
        except Exception:
            logger.exception("Sinkronisasi latar belakang gagal")

    task = asyncio.create_task(job())
    request.app.state.bg_tasks.add(task)
    task.add_done_callback(request.app.state.bg_tasks.discard)
    return {"started": True, "sources": sources or request.app.state.settings.source_list}


@router.api_route("/cron/sync", methods=["GET", "POST"])
async def cron_sync(
    request: Request,
    authorization: str | None = Header(default=None),
    x_cron_secret: str | None = Header(default=None),
) -> dict:
    """Endpoint untuk Vercel Cron (atau pemanggilan manual terjadwal)."""
    settings = request.app.state.settings
    secret = settings.cron_secret
    if not secret:
        raise HTTPException(
            status_code=403,
            detail="CRON_SECRET belum diset; endpoint sinkronisasi cron dinonaktifkan.",
        )

    provided = x_cron_secret or ""
    if authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip() or provided

    if not provided or not hmac.compare_digest(provided, secret):
        raise HTTPException(status_code=401, detail="Token cron tidak valid.")

    manager = request.app.state.sync_manager
    if manager.running:
        raise HTTPException(status_code=409, detail="Sinkronisasi sedang berjalan.")

    try:
        result = await asyncio.to_thread(manager.run)
    except SyncBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        logger.exception("Sinkronisasi cron gagal")
        raise HTTPException(
            status_code=500,
            detail="Sinkronisasi gagal; cek log server.",
        ) from None

    return {
        "ok": result.get("phase") in {"done", "partial"},
        "result": result,
    }


@router.post("/admin/upload", response_model=UploadResponse, status_code=201)
async def upload(
    request: Request,
    file: UploadFile = File(...),
    x_admin_token: str | None = Header(default=None),
) -> UploadResponse:
    _require_admin(request, x_admin_token)
    settings = request.app.state.settings
    max_bytes = MAX_UPLOAD_BYTES_SERVERLESS if settings.serverless else MAX_UPLOAD_BYTES
    filename, content = await _read_and_extract_upload(file, max_bytes=max_bytes, min_chars=100)

    store = request.app.state.store
    embedder = request.app.state.embedder

    def ingest() -> UploadResponse:
        digest = hashlib.sha256((filename + content).encode("utf-8")).hexdigest()[:20]
        doc_id = f"upload/{digest}"

        doc = SourceDoc(
            doc_id=doc_id,
            source="upload",
            title=filename,
            url=None,
            content=content,
        )
        strategy = str(getattr(settings, "chunk_strategy", "recursive"))
        chunks = chunk_document(
            content,
            strategy=strategy,
            max_chars=settings.chunk_size,
            overlap=settings.chunk_overlap,
        )
        if not chunks:
            raise HTTPException(status_code=422, detail="Dokumen tidak menghasilkan teks.")
        texts = [embedding_text(doc.title, chunk.heading, chunk.text) for chunk in chunks]
        vectors = embedder.encode_passages(texts)
        store.upsert_documents([(doc, chunks, vectors)])
        store.set_embedding_info(settings.embedding_model, int(vectors.shape[1]))
        store.record_source_state("upload")
        return UploadResponse(doc_id=doc_id, title=filename, chunks=len(chunks))

    return await asyncio.to_thread(ingest)
