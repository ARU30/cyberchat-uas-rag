from __future__ import annotations

import logging
import time

import httpx
import numpy as np

logger = logging.getLogger(__name__)


class RemoteEmbedder:
    """Embedding melalui API OpenAI-compatible (untuk deployment serverless)."""

    def __init__(
        self,
        model_name: str,
        base_url: str,
        api_key: str,
        dimension: int,
        batch_size: int = 64,
        timeout: float = 60.0,
        send_dimensions: bool | None = None,
    ) -> None:
        if dimension <= 0:
            raise ValueError("EMBEDDING_DIM harus lebih besar dari 0")
        self.model_name = model_name
        self.dimension = dimension
        self.batch_size = max(1, batch_size)
        if send_dimensions is None:
            # Google AI (gemini-embedding-001) mendukung pemotongan dimensi Matryoshka
            # (mis. 1536/768) agar tetap kompatibel dengan indeks HNSW pgvector (<= 2000).
            self.send_dimensions = "generativelanguage.googleapis.com" in base_url.lower()
        else:
            self.send_dimensions = bool(send_dimensions)
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._url = f"{base_url.rstrip('/')}/embeddings"
        self._client = httpx.Client(
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=15.0),
        )

    @property
    def is_loaded(self) -> bool:
        # Tidak ada model lokal yang perlu dimuat.
        return True

    def _embed(self, texts: list[str]) -> np.ndarray:
        payload: dict = {"model": self.model_name, "input": texts}
        if self.send_dimensions:
            payload["dimensions"] = self.dimension
        last_error: Exception | None = None

        for attempt in range(3):
            try:
                response = self._client.post(self._url, json=payload)
                response.raise_for_status()
                body = response.json()
                items = sorted(
                    body["data"],
                    key=lambda item: int(item.get("index", 0)),
                )
                if len(items) != len(texts):
                    raise RuntimeError(
                        f"API mengembalikan {len(items)} vektor untuk {len(texts)} teks"
                    )
                vectors = np.asarray(
                    [item["embedding"] for item in items],
                    dtype=np.float32,
                )
                if vectors.ndim != 2 or vectors.shape[1] != self.dimension:
                    actual = vectors.shape[1] if vectors.ndim == 2 else "tidak diketahui"
                    raise RuntimeError(
                        f"Dimensi embedding tidak cocok: API={actual}, "
                        f"EMBEDDING_DIM={self.dimension}. "
                        "Samakan nilainya dan reindex basis pengetahuan."
                    )
                norms = np.linalg.norm(vectors, axis=1, keepdims=True)
                return vectors / np.maximum(norms, 1e-12)
            except (httpx.HTTPError, KeyError, TypeError, ValueError, RuntimeError) as exc:
                last_error = exc
                if attempt < 2:
                    delay = 1.5 * (attempt + 1)
                    logger.warning("Embedding API gagal (percobaan %s/3): %s", attempt + 1, exc)
                    time.sleep(delay)

        raise RuntimeError(f"Embedding API gagal setelah 3 percobaan: {last_error}") from last_error

    def encode_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        parts = [
            self._embed(texts[start : start + self.batch_size])
            for start in range(0, len(texts), self.batch_size)
        ]
        return np.vstack(parts)

    def encode_query(self, text: str) -> np.ndarray:
        return self._embed([text])[0]

    def close(self) -> None:
        self._client.close()
