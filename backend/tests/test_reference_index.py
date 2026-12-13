import pytest
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException

from app.config import settings
from app.services import embeddings, reference_index
from app.services.reference_index import (
    ReferenceChunk,
    ReferenceIndexError,
    delete_folder,
    delete_reference,
    index_reference,
    remove_orphans,
    search,
    search_references,
)

RAP_VERSE = (
    "[Куплет 1]\n"
    "Я иду по улице и вижу как горит закат\n"
    "Мысли в голове несутся вразнобой\n"
    "Город засыпает, но я не сплю опять\n"
    "Каждый новый день как будто новый старт"
)

OTHER_VERSE = (
    "[Припев]\n"
    "Мы летим сквозь пустоту и звёздный дым\n"
    "На орбите тихо и темно"
)


@pytest.fixture
def index(monkeypatch):
    monkeypatch.setattr(settings, "qdrant_collection", "test_reference_texts")
    monkeypatch.setattr(settings, "embedding_provider", "hash")
    client = QdrantClient(":memory:")
    monkeypatch.setattr(reference_index, "_client", client)
    return client


def points_of(client: QdrantClient) -> list:
    records, _ = client.scroll(
        settings.qdrant_collection,
        with_payload=True,
        with_vectors=False,
        limit=1000,
    )
    return records


def test_index_and_search_returns_relevant_chunk_of_folder(index):
    index_reference(1, 10, "Рэп куплет", RAP_VERSE)
    index_reference(2, 20, "Другой рэп", RAP_VERSE)

    chunks = search(10, "я иду по улице и вижу как горит закат", top_k=3)

    assert chunks
    assert all(isinstance(chunk, ReferenceChunk) for chunk in chunks)
    assert all(chunk.folder_id == 10 for chunk in chunks)
    assert all(chunk.reference_id == 1 for chunk in chunks)
    assert chunks[0].title == "Рэп куплет"
    assert "я иду по улице" in chunks[0].text.lower()


def test_index_reference_returns_chunk_count(index, monkeypatch):
    monkeypatch.setattr(reference_index, "chunk_text", lambda text: ["a", "b", "c"])

    assert index_reference(1, 10, "Референс", "a|b|c") == 3
    assert len(points_of(index)) == 3


def test_reindex_with_fewer_chunks_removes_tail(index, monkeypatch):
    chunks = iter([["a", "b", "c"], ["a"]])
    monkeypatch.setattr(reference_index, "chunk_text", lambda text: next(chunks))
    index_reference(1, 10, "Референс", "длинный текст")
    assert len(points_of(index)) == 3

    assert index_reference(1, 10, "Референс", "короткий текст") == 1

    records = points_of(index)
    assert len(records) == 1
    assert records[0].payload["chunk_index"] == 0


def test_failed_embedding_keeps_previous_index(index, monkeypatch):
    index_reference(1, 10, "Референс", RAP_VERSE)
    before = len(points_of(index))
    original_embed = embeddings.embed

    def failing_embed(texts):
        if any("совсем другой" in text for text in texts):
            raise ReferenceIndexError("Сервис эмбеддингов недоступен")
        return original_embed(texts)

    monkeypatch.setattr(embeddings, "embed", failing_embed)

    with pytest.raises(ReferenceIndexError):
        index_reference(1, 10, "Референс", "совсем другой текст")

    assert len(points_of(index)) == before
    assert search(10, "я иду по улице и вижу как горит закат")


def test_delete_reference_is_idempotent(index):
    index_reference(1, 10, "Первый", RAP_VERSE)
    index_reference(2, 10, "Второй", RAP_VERSE)

    delete_reference(1)
    delete_reference(1)

    remaining = points_of(index)
    assert remaining
    assert all(record.payload["reference_id"] == 2 for record in remaining)


def test_delete_folder_removes_only_that_folder(index):
    index_reference(1, 10, "Первый", RAP_VERSE)
    index_reference(2, 20, "Второй", RAP_VERSE)

    delete_folder(10)
    delete_folder(10)

    remaining = points_of(index)
    assert remaining
    assert all(record.payload["folder_id"] == 20 for record in remaining)


def test_delete_without_collection_is_silent(monkeypatch):
    monkeypatch.setattr(settings, "qdrant_collection", "missing_collection")
    monkeypatch.setattr(reference_index, "_client", QdrantClient(":memory:"))

    delete_reference(1)
    delete_folder(1)


def test_remove_orphans_keeps_listed_references(index):
    index_reference(1, 10, "Первый", RAP_VERSE)
    index_reference(2, 10, "Второй", RAP_VERSE)
    index_reference(3, 20, "Чужой", RAP_VERSE)

    removed = remove_orphans(10, {1})

    assert removed == 1
    remaining = points_of(index)
    assert {record.payload["reference_id"] for record in remaining} == {1, 3}
    assert remove_orphans(10, {1}) == 0


def test_search_in_empty_folder_returns_empty(index):
    index_reference(1, 10, "Первый", RAP_VERSE)

    assert search(99, "любой запрос") == []


def test_search_without_collection_returns_empty(index):
    assert search(10, "любой запрос") == []


def test_search_references_returns_one_match_per_reference(index):
    index_reference(1, 10, "Длинный", RAP_VERSE * 6)
    index_reference(2, 10, "Другой", OTHER_VERSE)
    chunks = search(10, "я иду по улице и вижу как горит закат", top_k=30)

    # Порог -1: у хэш-эмбеддингов близость к чужому тексту бывает отрицательной.
    matches = search_references(
        10,
        "я иду по улице и вижу как горит закат",
        max_refs=5,
        min_score=-1.0,
    )

    assert len(chunks) > 2
    assert len([chunk for chunk in chunks if chunk.reference_id == 1]) > 1
    assert len(matches) == 2
    assert [match.reference_id for match in matches] == [1, 2]
    assert matches[0].title == "Длинный"
    assert matches[0].score > matches[1].score
    assert matches[0].score == max(
        chunk.score for chunk in chunks if chunk.reference_id == 1
    )


def test_search_references_groups_chunks_by_reference(monkeypatch):
    monkeypatch.setattr(
        reference_index,
        "search",
        lambda folder_id, query, top_k=5: [
            ReferenceChunk(1, 10, "Первый", 0, "начало", 0.31),
            ReferenceChunk(1, 10, "Первый", 1, "середина", 0.72),
            ReferenceChunk(2, 10, "Второй", 0, "другое", 0.55),
            ReferenceChunk(2, 10, "Второй", 1, "ещё другое", 0.21),
        ],
    )

    matches = search_references(10, "запрос", max_refs=5, min_score=0.0)

    assert [(match.reference_id, match.score) for match in matches] == [
        (1, 0.72),
        (2, 0.55),
    ]


def test_search_references_filters_by_min_score(monkeypatch):
    monkeypatch.setattr(
        reference_index,
        "search",
        lambda folder_id, query, top_k=5: [
            ReferenceChunk(1, 10, "Первый", 0, "близкий", 0.81),
            ReferenceChunk(2, 10, "Второй", 0, "слабый", 0.42),
        ],
    )

    matches = search_references(10, "запрос", max_refs=5, min_score=0.5)

    assert [match.reference_id for match in matches] == [1]


def test_search_references_keeps_best_match_below_threshold(monkeypatch):
    monkeypatch.setattr(
        reference_index,
        "search",
        lambda folder_id, query, top_k=5: [
            ReferenceChunk(1, 10, "Первый", 0, "слабый", 0.31),
            ReferenceChunk(2, 10, "Второй", 0, "ещё слабее", 0.12),
        ],
    )

    matches = search_references(10, "запрос", max_refs=5, min_score=0.7)

    assert [(match.reference_id, match.score) for match in matches] == [(1, 0.31)]


def test_search_references_limits_number_of_references(monkeypatch):
    monkeypatch.setattr(
        reference_index,
        "search",
        lambda folder_id, query, top_k=5: [
            ReferenceChunk(1, 10, "Первый", 0, "раз", 0.90),
            ReferenceChunk(2, 10, "Второй", 0, "два", 0.80),
            ReferenceChunk(3, 10, "Третий", 0, "три", 0.70),
        ],
    )

    matches = search_references(10, "запрос", max_refs=2, min_score=0.0)

    assert [match.reference_id for match in matches] == [1, 2]


def test_search_references_without_hits_returns_empty(monkeypatch):
    monkeypatch.setattr(reference_index, "search", lambda *args, **kwargs: [])

    assert search_references(10, "запрос", max_refs=3, min_score=0.0) == []
    assert search_references(10, "запрос", max_refs=0, min_score=0.0) == []


def test_dimension_mismatch_reports_recreate(index):
    index.create_collection(
        "test_reference_texts",
        vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE),
    )

    with pytest.raises(ReferenceIndexError) as error:
        index_reference(1, 10, "Первый", RAP_VERSE)

    assert "пересоздайте индекс" in str(error.value).lower()


def test_qdrant_failure_is_reported_as_index_error(monkeypatch):
    class BrokenClient:
        def collection_exists(self, name):
            raise RuntimeError("connection refused")

    monkeypatch.setattr(settings, "qdrant_collection", "test_reference_texts")
    monkeypatch.setattr(settings, "embedding_provider", "hash")
    monkeypatch.setattr(reference_index, "_client", BrokenClient())

    with pytest.raises(ReferenceIndexError):
        index_reference(1, 10, "Первый", RAP_VERSE)


class UnreachableClient:
    """Клиент Qdrant с недоступным сервером: любой вызов бросает переданную ошибку."""

    def __init__(self, error: Exception):
        self.error = error

    def __getattr__(self, name):
        def _fail(*args, **kwargs):
            raise self.error

        return _fail


def broken_index(monkeypatch, error: Exception) -> None:
    monkeypatch.setattr(settings, "qdrant_collection", "test_reference_texts")
    monkeypatch.setattr(settings, "embedding_provider", "hash")
    monkeypatch.setattr(reference_index, "_client", UnreachableClient(error))


def response_handling_error() -> ResponseHandlingException:
    return ResponseHandlingException(ConnectionError("qdrant is down"))


@pytest.mark.parametrize(
    "error", [response_handling_error(), ConnectionError("connection refused")]
)
def test_search_reports_client_error_as_index_error(monkeypatch, error):
    broken_index(monkeypatch, error)

    with pytest.raises(ReferenceIndexError) as raised:
        search(10, "любой запрос")

    assert "Qdrant" in str(raised.value)


def test_index_reference_reports_client_error_as_index_error(monkeypatch):
    broken_index(monkeypatch, response_handling_error())

    with pytest.raises(ReferenceIndexError):
        index_reference(1, 10, "Первый", RAP_VERSE)


def test_delete_reference_reports_client_error_as_index_error(monkeypatch):
    broken_index(monkeypatch, response_handling_error())

    with pytest.raises(ReferenceIndexError):
        delete_reference(1)
