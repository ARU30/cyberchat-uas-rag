from __future__ import annotations

import numpy as np

from app.pg import normalize_database_url
from app.rag.utils import vector_literal


def test_normalize_database_url() -> None:
    assert (
        normalize_database_url("postgres://user:pass@host/db") == "postgresql://user:pass@host/db"
    )
    assert (
        normalize_database_url("postgresql://user:pass@host/db") == "postgresql://user:pass@host/db"
    )


def test_vector_literal_round_trip() -> None:
    literal = vector_literal(np.array([0.1, -0.25, 0.0], dtype=np.float32))
    assert literal.startswith("[") and literal.endswith("]")
    values = [float(part) for part in literal[1:-1].split(",")]
    assert values == [0.1, -0.25, 0.0]
