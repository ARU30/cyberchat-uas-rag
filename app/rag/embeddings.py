from __future__ import annotations

import os
import threading

import numpy as np

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
# Jalur xet dapat menggantung di sebagian jaringan; CDN biasa lebih andal.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")


class Embedder:
    """Wrapper sentence-transformers yang dimuat malas (lazy) dan thread-safe."""

    def __init__(
        self,
        model_name: str,
        batch_size: int = 32,
        query_prefix: str = "query: ",
        passage_prefix: str = "passage: ",
        device: str = "auto",
    ) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self.device = device
        self._model = None
        self._load_lock = threading.Lock()
        self._encode_lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                kwargs: dict = {}
                if self.device and self.device != "auto":
                    kwargs["device"] = self.device
                try:
                    self._model = SentenceTransformer(
                        self.model_name, local_files_only=True, **kwargs
                    )
                except Exception:
                    self._model = SentenceTransformer(self.model_name, **kwargs)
        return self._model

    def encode_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, 0), dtype=np.float32)
        model = self._ensure_model()
        inputs = [f"{self.passage_prefix}{t}" for t in texts]
        with self._encode_lock:
            vectors = model.encode(
                inputs,
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return np.asarray(vectors, dtype=np.float32)

    def encode_query(self, text: str) -> np.ndarray:
        model = self._ensure_model()
        with self._encode_lock:
            vector = model.encode(
                [f"{self.query_prefix}{text}"],
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        return np.asarray(vector[0], dtype=np.float32)
