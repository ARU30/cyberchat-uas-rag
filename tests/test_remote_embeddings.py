from __future__ import annotations

import httpx
import numpy as np
import pytest

from app.rag.remote_embeddings import RemoteEmbedder


class FakeResponse:
    def __init__(self, data: list[dict]) -> None:
        self._data = data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"data": self._data}


class FakeClient:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict]] = []

    def post(self, url: str, json: dict) -> FakeResponse:  # noqa: A002
        self.calls.append((url, json))
        return self.responses.pop(0)

    def close(self) -> None:
        return None


def make_embedder(batch_size: int = 2, dimension: int = 2) -> RemoteEmbedder:
    embedder = RemoteEmbedder(
        model_name="test-embedding",
        base_url="https://example.test/v1/",
        api_key="rahasia",
        dimension=dimension,
        batch_size=batch_size,
        timeout=1,
    )
    embedder._client.close()
    return embedder


def test_encode_passages_sorts_normalizes_and_batches() -> None:
    embedder = make_embedder()
    client = FakeClient(
        [
            FakeResponse(
                [
                    {"index": 1, "embedding": [0.0, 2.0]},
                    {"index": 0, "embedding": [3.0, 4.0]},
                ]
            ),
            FakeResponse([{"index": 0, "embedding": [6.0, 8.0]}]),
        ]
    )
    embedder._client = client

    vectors = embedder.encode_passages(["satu", "dua", "tiga"])

    assert vectors.shape == (3, 2)
    np.testing.assert_allclose(vectors[0], [0.6, 0.8], rtol=1e-6)
    np.testing.assert_allclose(vectors[1], [0.0, 1.0], rtol=1e-6)
    np.testing.assert_allclose(vectors[2], [0.6, 0.8], rtol=1e-6)
    assert len(client.calls) == 2
    assert client.calls[0][0] == "https://example.test/v1/embeddings"
    assert client.calls[0][1] == {"model": "test-embedding", "input": ["satu", "dua"]}
    assert client.calls[1][1]["input"] == ["tiga"]


def test_encode_passages_empty_returns_dimensioned_matrix() -> None:
    embedder = make_embedder(dimension=384)
    vectors = embedder.encode_passages([])
    assert vectors.shape == (0, 384)


def test_encode_query_rejects_wrong_dimension(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr("app.rag.remote_embeddings.time.sleep", lambda _seconds: None)
    embedder = make_embedder()
    client = FakeClient(
        [
            FakeResponse([{"index": 0, "embedding": [1.0, 2.0, 3.0]}]),
            FakeResponse([{"index": 0, "embedding": [1.0, 2.0, 3.0]}]),
            FakeResponse([{"index": 0, "embedding": [1.0, 2.0, 3.0]}]),
        ]
    )
    embedder._client = client

    with pytest.raises(RuntimeError, match="Dimensi embedding tidak cocok"):
        embedder.encode_query("tes")
    assert len(client.calls) == 3


def test_remote_embedder_uses_bearer_header() -> None:
    embedder = RemoteEmbedder(
        model_name="test-embedding",
        base_url="https://example.test/v1",
        api_key="rahasia",
        dimension=2,
    )
    try:
        assert embedder._client.headers["Authorization"] == "Bearer rahasia"
    finally:
        embedder.close()


def test_google_ai_base_url_sends_dimensions_automatically() -> None:
    embedder = RemoteEmbedder(
        model_name="gemini-embedding-001",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key="AIzaTest",
        dimension=3,
    )
    embedder._client.close()
    client = FakeClient([FakeResponse([{"index": 0, "embedding": [0.0, 3.0, 4.0]}])])
    embedder._client = client

    vector = embedder.encode_query("apa itu zero trust?")
    assert client.calls[0][1] == {
        "model": "gemini-embedding-001",
        "input": ["apa itu zero trust?"],
        "dimensions": 3,
    }
    np.testing.assert_allclose(vector, [0.0, 0.6, 0.8], rtol=1e-6)


def test_http_error_is_wrapped(monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr("app.rag.remote_embeddings.time.sleep", lambda _seconds: None)

    class FailingClient:
        def post(self, url: str, json: dict):  # noqa: A002, ANN201
            raise httpx.ConnectError("offline")

    embedder = make_embedder()
    embedder._client = FailingClient()

    with pytest.raises(RuntimeError, match="Embedding API gagal setelah 3 percobaan"):
        embedder.encode_query("tes")
