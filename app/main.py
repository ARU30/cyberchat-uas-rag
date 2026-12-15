from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import router
from .config import get_settings
from .factory import build_embedder, build_store, close_resource
from .rag.pipeline import ChatPipeline
from .rag.translator import Translator
from .sync import SyncManager

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "public"
ASSETS_DIR = WEB_DIR / "assets"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    store = build_store(settings)
    embedder = build_embedder(settings)
    sync_manager = SyncManager(settings, store, embedder)

    translator = None
    if settings.translate_to_indonesian:
        if settings.serverless:
            logger.info(
                "Terjemahan lokal dinonaktifkan di serverless; "
                "jawaban natural memakai LLM berbahasa Indonesia."
            )
        else:
            translator = Translator(
                model_name=settings.translation_model,
                device=settings.embedding_device,
                max_chars=settings.translation_max_chars,
            )
    pipeline = ChatPipeline(store, embedder, settings, translator)

    app.state.settings = settings
    app.state.store = store
    app.state.embedder = embedder
    app.state.sync_manager = sync_manager
    app.state.translator = translator
    app.state.pipeline = pipeline
    app.state.bg_tasks = set()

    scheduler = None
    if not settings.serverless:
        from .scheduler import start_scheduler

        scheduler = start_scheduler(app)
    app.state.scheduler = scheduler

    if (
        not settings.serverless
        and settings.sync_enabled
        and settings.sync_on_startup
        and store.should_sync(settings.sync_interval_hours)
    ):
        logger.info("Basis pengetahuan belum diperbarui; memulai sinkronisasi latar belakang")

        async def startup_sync() -> None:
            try:
                await asyncio.to_thread(sync_manager.run)
            except Exception:
                logger.exception("Sinkronisasi startup gagal")

        task = asyncio.create_task(startup_sync())
        app.state.bg_tasks.add(task)
        task.add_done_callback(app.state.bg_tasks.discard)

    logger.info(
        "CyberGuard siap | backend=%s | dokumen=%s | strict_grounding=%s | LLM=%s",
        settings.database_backend,
        store.stats()["documents"],
        settings.strict_grounding,
        settings.llm_model if settings.llm_api_key else "mode ekstraktif",
    )

    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        close_resource(store)
        close_resource(embedder)


app = FastAPI(
    title="CyberGuard ID",
    description="Chatbot RAG Berita & Jurnal Keamanan Siber Nasional dan Internasional (Auto-Sync RSS + Strict Grounding + RL Re-ranking).",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(router)
if ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")
