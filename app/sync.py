from __future__ import annotations

import copy
import hashlib
import logging
import threading
from typing import Any

import numpy as np

from .config import Settings
from .models import SourceDoc, TextChunk
from .rag.chunker import chunk_markdown, embedding_text
from .rag.embeddings import Embedder
from .rag.store import Store
from .rag.utils import utcnow
from .sources import build_sources

logger = logging.getLogger(__name__)


class SyncBusy(RuntimeError):
    pass


class SyncManager:
    """Sinkronisasi inkremental sumber data ke basis pengetahuan."""

    def __init__(self, settings: Settings, store: Store, embedder: Embedder) -> None:
        self.settings = settings
        self.store = store
        self.embedder = embedder
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._running = threading.Event()
        self._state: dict[str, Any] = {
            "running": False,
            "phase": "idle",
            "message": "Belum ada sinkronisasi pada proses ini.",
            "started_at": None,
            "finished_at": None,
            "docs_seen": 0,
            "docs_changed": 0,
            "docs_deleted": 0,
            "chunks_added": 0,
            "processed_chunks": 0,
            "total_chunks": 0,
            "errors": [],
            "results": [],
        }

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            return copy.deepcopy(self._state)

    def _set(self, **changes: Any) -> None:
        with self._state_lock:
            self._state.update(changes)

    def run(self, sources: list[str] | None = None, force: bool = False) -> dict[str, Any]:
        if not self._run_lock.acquire(blocking=False):
            raise SyncBusy("Sinkronisasi lain sedang berjalan")
        self._running.set()
        started = utcnow()
        self._set(
            running=True,
            phase="starting",
            message="Menyiapkan sinkronisasi…",
            started_at=started,
            finished_at=None,
            docs_seen=0,
            docs_changed=0,
            docs_deleted=0,
            chunks_added=0,
            processed_chunks=0,
            total_chunks=0,
            errors=[],
            results=[],
        )
        successes = 0

        try:
            selected = sources or self.settings.source_list
            registry = build_sources(
                selected,
                github_token=self.settings.github_token,
                llm_api_key=self.settings.llm_api_key,
                llm_model=self.settings.llm_model,
                llm_base_url=self.settings.llm_base_url,
                news_extra_feeds=self.settings.news_extra_feeds,
            )

            info = self.store.embedding_info()
            if info["model"] and info["model"] != self.settings.embedding_model:
                force = True
                self._set(
                    message=(
                        f"Model embedding berubah ({info['model']} → "
                        f"{self.settings.embedding_model}); reindex penuh."
                    )
                )
                logger.warning("Model embedding berubah, memaksa reindex penuh")

            for name, source in registry.items():
                self._set(
                    phase="fetching",
                    message=f"Mengambil data terbaru dari {name}…",
                )
                logger.info("Sync %s: fetching", name)
                try:
                    docs = source.fetch()
                    if not docs:
                        raise RuntimeError("Sumber tidak mengembalikan dokumen")
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    logger.exception("Sync %s gagal saat fetch", name)
                    self.store.record_source_state(name, error=message[:1000])
                    with self._state_lock:
                        self._state["errors"].append(f"{name}: {message}")
                        self._state["results"].append(
                            {"source": name, "status": "error", "error": message}
                        )
                    continue

                self._set(
                    docs_seen=self.status()["docs_seen"] + len(docs),
                    message=f"Memproses {len(docs)} dokumen dari {name}…",
                )
                try:
                    stats = self._sync_documents(name, docs, force)
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    logger.exception("Sync %s gagal saat memproses", name)
                    self.store.record_source_state(name, error=message[:1000])
                    with self._state_lock:
                        self._state["errors"].append(f"{name}: {message}")
                        self._state["results"].append(
                            {"source": name, "status": "error", "error": message}
                        )
                    continue

                self.store.record_source_state(name)
                successes += 1
                with self._state_lock:
                    self._state["results"].append({"source": name, "status": "ok", **stats})
                logger.info("Sync %s selesai: %s", name, stats)

            finished = utcnow()
            if successes:
                self.store.set_meta("last_sync_at", finished)

            errors = self.status()["errors"]
            if successes and not errors:
                phase, message = "done", "Sinkronisasi selesai."
            elif successes:
                phase, message = "partial", "Sinkronisasi selesai dengan sebagian error."
            else:
                phase, message = "error", "Sinkronisasi gagal; data lama tetap digunakan."

            self._set(
                running=False,
                phase=phase,
                message=message,
                finished_at=finished,
            )
            return self.status()

        except Exception as exc:
            logger.exception("Sinkronisasi gagal total")
            self._set(
                running=False,
                phase="error",
                message=f"Sinkronisasi gagal: {exc}",
                finished_at=utcnow(),
                errors=self.status()["errors"] + [str(exc)],
            )
            raise
        finally:
            self._running.clear()
            self._run_lock.release()

    def _sync_documents(self, source_name: str, docs: list[SourceDoc], force: bool) -> dict:
        existing = self.store.document_hashes(source_name)
        fetched_ids = {doc.doc_id for doc in docs}
        to_delete = [doc_id for doc_id in existing if doc_id not in fetched_ids]

        changed: list[tuple[SourceDoc, list[TextChunk]]] = []
        for doc in docs:
            digest = hashlib.sha256(doc.content.encode("utf-8")).hexdigest()
            if not force and existing.get(doc.doc_id) == digest:
                continue
            chunks = chunk_markdown(
                doc.content,
                max_chars=self.settings.chunk_size,
                overlap=self.settings.chunk_overlap,
            )
            if chunks:
                changed.append((doc, chunks))

        total_chunks = sum(len(chunks) for _, chunks in changed)
        self._set(
            docs_changed=self.status()["docs_changed"] + len(changed),
            docs_deleted=self.status()["docs_deleted"] + len(to_delete),
            total_chunks=self.status()["total_chunks"] + total_chunks,
            message=(
                f"{source_name}: {len(changed)} dokumen berubah, "
                f"{total_chunks} potongan akan di-embed."
            ),
        )

        if not changed:
            if to_delete:
                self.store.delete_documents(to_delete)
            return {"changed": 0, "deleted": len(to_delete), "chunks": 0}

        texts: list[str] = []
        for doc, chunks in changed:
            for chunk in chunks:
                texts.append(embedding_text(doc.title, chunk.heading, chunk.text))

        batch = max(16, min(self.settings.embedding_batch_size, 64))
        parts: list[np.ndarray] = []
        for start in range(0, len(texts), batch):
            self._set(
                phase="embedding",
                message=f"Menghitung embedding {start}/{len(texts)} potongan…",
                processed_chunks=start,
            )
            parts.append(self.embedder.encode_passages(texts[start : start + batch]))
            self._set(processed_chunks=min(start + batch, len(texts)))

        vectors = np.vstack(parts)
        entries = []
        offset = 0
        for doc, chunks in changed:
            entries.append((doc, chunks, vectors[offset : offset + len(chunks)]))
            offset += len(chunks)

        self._set(phase="indexing", message="Menyimpan ke basis pengetahuan…")
        inserted = self.store.upsert_documents(entries)
        self.store.set_embedding_info(self.settings.embedding_model, int(vectors.shape[1]))
        if to_delete:
            self.store.delete_documents(to_delete)

        self._set(chunks_added=self.status()["chunks_added"] + inserted)
        return {"changed": len(changed), "deleted": len(to_delete), "chunks": inserted}
