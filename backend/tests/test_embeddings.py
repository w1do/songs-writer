import json

import httpx
import pytest

from app.config import settings
from app.services import embeddings
from app.services.embeddings import embed
from app.services.reference_index import ReferenceIndexError

SECRET_KEY = "secret-test-key-123"


@pytest.fixture
def hash_provider(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "hash")


@pytest.fixture
def api_provider(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "api")
    monkeypatch.setattr(settings, "embedding_base_url", "https://embed.example.test/api/v1")
    monkeypatch.setattr(settings, "embedding_api_key", SECRET_KEY)
    monkeypatch.setattr(settings, "ai_embedding_model", "test-embedding-model")
    monkeypatch.setattr(settings, "ai_timeout_seconds", 5.0)
    monkeypatch.setattr(embeddings, "RETRY_DELAY_SECONDS", 0.0)


def embedding_response(count: int, dimension: int = 4) -> httpx.Response:
    body = {
        "data": [
            {"index": index, "embedding": [float(index + 1)] * dimension}
            for index in range(count)
        ]
    }
    return httpx.Response(200, json=body)


def use_transport(monkeypatch, handler):
    monkeypatch.setattr(embeddings, "HTTP_TRANSPORT", httpx.MockTransport(handler))


def test_hash_embedder_is_deterministic_and_normalized(hash_provider):
    first = embed(["я иду по улице вижу закат"])
    second = embed(["я иду по улице вижу закат"])

    assert first == second
    assert len(first[0]) == embeddings.HASH_DIMENSION
    norm = sum(value * value for value in first[0]) ** 0.5
    assert norm == pytest.approx(1.0)


def test_hash_embedder_puts_similar_texts_closer(hash_provider):
    similar, close, far = embed(
        [
            "я иду по улице и вижу как горит закат",
            "я иду по улице и вижу как горит рассвет",
            "космический корабль летит сквозь тёмную пустоту",
        ]
    )
    assert _cosine(similar, close) > _cosine(similar, far)


def test_hash_embedder_handles_empty_text(hash_provider):
    vector = embed([""])[0]

    assert len(vector) == embeddings.HASH_DIMENSION
    assert all(value == 0.0 for value in vector)


def test_api_embedder_sends_batches(api_provider, monkeypatch):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return embedding_response(len(_input_of(request)))

    use_transport(monkeypatch, handler)
    texts = [f"строка {index}" for index in range(70)]

    vectors = embed(texts)

    assert len(vectors) == 70
    assert len(requests) == 3
    assert [len(_input_of(request)) for request in requests] == [32, 32, 6]
    first = requests[0]
    assert str(first.url) == "https://embed.example.test/api/v1/embeddings"
    assert first.headers["authorization"] == f"Bearer {SECRET_KEY}"
    assert _json_of(first)["model"] == "test-embedding-model"


def test_api_embedder_retries_on_server_error(api_provider, monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(503, json={"error": "busy"})
        return embedding_response(1)

    use_transport(monkeypatch, handler)

    vectors = embed(["одна строка"])

    assert len(calls) == 2
    assert vectors == [[1.0, 1.0, 1.0, 1.0]]


def test_api_embedder_fails_after_retries_without_leaking_key(api_provider, monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(429, json={"error": "rate limit"})

    use_transport(monkeypatch, handler)

    with pytest.raises(ReferenceIndexError) as error:
        embed(["одна строка"])

    assert len(calls) == embeddings.MAX_RETRIES + 1
    assert SECRET_KEY not in str(error.value)


def test_api_embedder_reports_client_error(api_provider, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    use_transport(monkeypatch, handler)

    with pytest.raises(ReferenceIndexError) as error:
        embed(["одна строка"])

    assert "401" in str(error.value)
    assert SECRET_KEY not in str(error.value)


def test_api_embedder_requires_key(api_provider, monkeypatch):
    monkeypatch.setattr(settings, "embedding_api_key", "")
    monkeypatch.setattr(settings, "ai_api_key", "")

    with pytest.raises(ReferenceIndexError):
        embed(["одна строка"])


def test_unknown_provider_raises(monkeypatch):
    monkeypatch.setattr(settings, "embedding_provider", "unknown")

    with pytest.raises(ReferenceIndexError):
        embed(["одна строка"])


def test_embed_empty_list_returns_empty():
    assert embed([]) == []


def _input_of(request: httpx.Request) -> list[str]:
    return json.loads(request.content.decode("utf-8"))["input"]


def _json_of(request: httpx.Request) -> dict:
    return json.loads(request.content.decode("utf-8"))


def _cosine(first: list[float], second: list[float]) -> float:
    return sum(a * b for a, b in zip(first, second, strict=True))
