from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime

import numpy as np

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def fts_tokens(query: str, limit: int = 12) -> list[str]:
    """Token sederhana untuk pencarian FTS/BM25."""
    tokens = _TOKEN_RE.findall(query.lower())
    seen: list[str] = []
    for token in tokens:
        if len(token) < 2:
            continue
        if token not in seen:
            seen.append(token)
    return seen[:limit]


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def vector_literal(vector: np.ndarray) -> str:
    """Format vektor NumPy sebagai literal pgvector, mis. '[0.1,0.2]'."""
    values = np.asarray(vector, dtype=np.float32).reshape(-1)
    if values.size == 0:
        raise ValueError("Vektor kosong")
    if not np.isfinite(values).all():
        raise ValueError("Vektor mengandung NaN/Infinity")
    return "[" + ",".join(f"{float(value):.7g}" for value in values) + "]"
