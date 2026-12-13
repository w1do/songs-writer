"""Векторный индекс текстов референсов в Qdrant.

Текст референса режется на чанки, для чанков считаются эмбеддинги и
складываются в коллекцию Qdrant с метаданными папки и референса. Поиск
выполняется только в пределах выбранной папки.

Клиент Qdrant создаётся лениво: приложение стартует и без Qdrant, а ошибка
возникает только при обращении к индексу и приходит как ReferenceIndexError.
"""

import logging
import uuid
from dataclasses import dataclass
from typing import Any

from app.config import settings
from app.services.chunking import chunk_text

logger = logging.getLogger(__name__)

# Пространство имён для детерминированных идентификаторов точек.
POINT_NAMESPACE = uuid.UUID("6f3d1c1e-9b0b-5c0e-8f0a-2b6c1d4e7a90")

# Клиент Qdrant: модульная переменная, её подменяют в тестах на ":memory:".
_client: Any = None


class ReferenceIndexError(Exception):
    """Ошибка индекса референсов с понятным пользователю текстом по-русски."""


@dataclass
class ReferenceChunk:
    reference_id: int
    folder_id: int
    title: str
    chunk_index: int
    text: str
    score: float


@dataclass
class ReferenceMatch:
    """Референс, выбранный смысловым поиском, и его лучший score по чанкам."""

    reference_id: int
    title: str
    score: float


def get_client() -> Any:
    """Лениво создать клиент Qdrant; используется и тестами."""
    global _client
    if _client is None:
        _client = _create_client()
    return _client


def set_client(client: Any) -> None:
    """Подменить клиент Qdrant (тесты и повторная инициализация)."""
    global _client
    _client = client


def _create_client() -> Any:
    from qdrant_client import QdrantClient

    return QdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key or None,
        timeout=settings.ai_timeout_seconds,
    )


def index_reference(reference_id: int, folder_id: int, title: str, text: str) -> int:
    """Проиндексировать референс, вернуть число чанков.

    Сначала считаются эмбеддинги, и только потом пишется индекс: при ошибке
    прежний индекс референса остаётся нетронутым. Устаревшие точки хвоста
    (chunk_index >= нового числа чанков) удаляются.
    """
    chunks = chunk_text(text)
    if not chunks:
        _delete_by_field("reference_id", reference_id)
        return 0
    # Импорт внутри функции снимает цикл: embeddings использует ReferenceIndexError.
    from app.services.embeddings import embed

    vectors = embed(chunks)
    if len(vectors) != len(chunks):
        raise ReferenceIndexError("Сервис эмбеддингов вернул неверное число векторов.")
    _run_qdrant("индексация референса", _upsert_chunks, reference_id, folder_id, title, chunks, vectors)
    _run_qdrant(
        "удаление устаревших чанков",
        _delete_stale_chunks,
        reference_id,
        len(chunks),
    )
    return len(chunks)


def delete_reference(reference_id: int) -> None:
    """Удалить все точки референса; повторный вызов безопасен."""
    _delete_by_field("reference_id", reference_id)


def delete_folder(folder_id: int) -> None:
    """Удалить все точки папки; если коллекции нет — ничего не делает."""
    _delete_by_field("folder_id", folder_id)


def remove_orphans(folder_id: int, keep_reference_ids: set[int]) -> int:
    """Удалить точки папки, чьих reference_id нет в keep; вернуть их число."""
    keep = {int(value) for value in keep_reference_ids}
    client = _safe_client()
    if client is None:
        return 0
    points = _run_qdrant(
        "чтение точек папки",
        _scroll_points,
        client,
        _folder_filter(folder_id),
    )
    orphans = {
        int(point.payload["reference_id"])
        for point in points
        if point.payload
        and "reference_id" in point.payload
        and int(point.payload["reference_id"]) not in keep
    }
    if not orphans:
        return 0
    _run_qdrant(
        "удаление осиротевших точек",
        _delete_points,
        client,
        _and_filter(
            _folder_filter(folder_id),
            _match_filter("reference_id", sorted(orphans)),
        ),
    )
    return len(orphans)


def search(folder_id: int, query: str, top_k: int = 5) -> list[ReferenceChunk]:
    """Смысловой поиск строго в пределах папки, отсортированный по score."""
    if not query or not query.strip() or top_k <= 0:
        return []
    client = _safe_client()
    if client is None:
        return []
    from app.services.embeddings import embed

    vector = embed([query.strip()])[0]
    if _collection_size(client) is None:
        return []
    _ensure_dimension(client, len(vector))
    hits = _run_qdrant(
        "смысловой поиск",
        _query_points,
        client,
        vector,
        top_k,
        _folder_filter(folder_id),
    )
    result: list[ReferenceChunk] = []
    for point in hits:
        payload = point.payload or {}
        result.append(
            ReferenceChunk(
                reference_id=int(payload.get("reference_id", 0)),
                folder_id=int(payload.get("folder_id", folder_id)),
                title=str(payload.get("title", "")),
                chunk_index=int(payload.get("chunk_index", 0)),
                text=str(payload.get("text", "")),
                score=float(point.score or 0.0),
            )
        )
    result.sort(key=lambda chunk: chunk.score, reverse=True)
    return result


def search_references(
    folder_id: int,
    query: str,
    *,
    max_refs: int,
    min_score: float = 0.0,
    chunk_limit: int | None = None,
) -> list[ReferenceMatch]:
    """Выбрать референсы по смыслу: один лучший score на референс.

    Чанков запрашивается больше, чем нужно текстов, и они группируются по
    reference_id: оценка референса — максимальный score его чанков, так что
    повторяющийся припев не занимает все места в выдаче. Референсы ниже
    min_score отбрасываются. Если порог не прошёл ни один, но попадания есть,
    возвращается один лучший: модель не должна остаться без образца.
    """
    limit = (
        chunk_limit if chunk_limit is not None else settings.reference_search_chunk_limit
    )
    if max_refs <= 0 or limit <= 0:
        return []
    best: dict[int, ReferenceMatch] = {}
    for chunk in search(folder_id, query, top_k=limit):
        current = best.get(chunk.reference_id)
        if current is None or chunk.score > current.score:
            best[chunk.reference_id] = ReferenceMatch(
                reference_id=chunk.reference_id,
                title=chunk.title,
                score=chunk.score,
            )
    matches = sorted(best.values(), key=lambda match: match.score, reverse=True)
    above_threshold = [match for match in matches if match.score >= min_score]
    return (above_threshold or matches[:1])[:max_refs]


def _run_qdrant(action: str, function: Any, *args: Any, **kwargs: Any) -> Any:
    """Выполнить операцию Qdrant, превратив любую ошибку в ReferenceIndexError."""
    try:
        return function(*args, **kwargs)
    except ReferenceIndexError:
        raise
    except Exception as exc:
        logger.error(
            "Qdrant operation failed: action=%s error=%s",
            action,
            type(exc).__name__,
        )
        raise ReferenceIndexError(
            f"Не удалось выполнить операцию с индексом референсов ({action}): "
            "Qdrant недоступен или вернул ошибку."
        ) from exc


def _safe_client() -> Any:
    try:
        return get_client()
    except Exception as exc:
        logger.error("Qdrant client init failed: error=%s", type(exc).__name__)
        raise ReferenceIndexError(
            "Не удалось подключиться к Qdrant для индекса референсов."
        ) from exc


def _models() -> Any:
    from qdrant_client import models

    return models


def _collection_name() -> str:
    return settings.qdrant_collection


def _collection_size(client: Any) -> int | None:
    """Размерность существующей коллекции или None, если её нет."""
    if not _run_qdrant("проверка коллекции", client.collection_exists, _collection_name()):
        return None
    info = _run_qdrant("чтение коллекции", client.get_collection, _collection_name())
    vectors = info.config.params.vectors
    return getattr(vectors, "size", None)


def _ensure_collection(client: Any, size: int) -> None:
    """Создать коллекцию под размерность вектора и payload-индексы."""
    existing = _collection_size(client)
    if existing is not None:
        if existing != size:
            raise _dimension_mismatch(existing, size)
        return
    models = _models()
    _run_qdrant(
        "создание коллекции",
        client.create_collection,
        _collection_name(),
        vectors_config=models.VectorParams(
            size=size,
            distance=models.Distance.COSINE,
        ),
    )
    for field in ("folder_id", "reference_id"):
        _run_qdrant(
            "создание индекса payload",
            client.create_payload_index,
            _collection_name(),
            field,
            field_schema=models.PayloadSchemaType.INTEGER,
        )


def _ensure_dimension(client: Any, size: int) -> None:
    existing = _collection_size(client)
    if existing is not None and existing != size:
        raise _dimension_mismatch(existing, size)


def _dimension_mismatch(existing: int, size: int) -> ReferenceIndexError:
    return ReferenceIndexError(
        "Размерность коллекции референсов не совпадает с моделью эмбеддингов: "
        f"в Qdrant {existing}, у модели {size}. Модель эмбеддингов изменилась — "
        "пересоздайте индекс референсов."
    )


def _point_id(reference_id: int, chunk_index: int) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, f"reference:{reference_id}:chunk:{chunk_index}"))


def _upsert_chunks(
    reference_id: int,
    folder_id: int,
    title: str,
    chunks: list[str],
    vectors: list[list[float]],
) -> None:
    client = _safe_client()
    _ensure_collection(client, len(vectors[0]))
    models = _models()
    points = [
        models.PointStruct(
            id=_point_id(reference_id, index),
            vector=vector,
            payload={
                "reference_id": reference_id,
                "folder_id": folder_id,
                "title": title,
                "chunk_index": index,
                "text": chunk,
            },
        )
        for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
    ]
    client.upsert(_collection_name(), points=points)


def _delete_stale_chunks(reference_id: int, chunks_count: int) -> None:
    client = _safe_client()
    if _collection_size(client) is None:
        return
    models = _models()
    stale_filter = _and_filter(
        _match_filter("reference_id", [reference_id]),
        models.Filter(
            must=[
                models.FieldCondition(
                    key="chunk_index",
                    range=models.Range(gte=chunks_count),
                )
            ]
        ),
    )
    _delete_points(client, stale_filter)


def _match_filter(key: str, values: list[Any]) -> Any:
    models = _models()
    if len(values) == 1:
        return models.Filter(
            must=[models.FieldCondition(key=key, match=models.MatchValue(value=values[0]))]
        )
    return models.Filter(
        must=[models.FieldCondition(key=key, match=models.MatchAny(any=values))]
    )


def _folder_filter(folder_id: int) -> Any:
    return _match_filter("folder_id", [folder_id])


def _and_filter(first: Any, second: Any) -> Any:
    models = _models()
    return models.Filter(must=[*(first.must or []), *(second.must or [])])


def _delete_points(client: Any, points_filter: Any) -> None:
    models = _models()
    client.delete(
        _collection_name(),
        points_selector=models.FilterSelector(filter=points_filter),
    )


def _delete_by_field(field: str, value: int) -> None:
    client = _safe_client()
    if _collection_size(client) is None:
        return
    _run_qdrant(
        "удаление точек референса",
        _delete_points,
        client,
        _match_filter(field, [value]),
    )


def _scroll_points(client: Any, points_filter: Any) -> list[Any]:
    records: list[Any] = []
    offset = None
    while True:
        page, offset = client.scroll(
            _collection_name(),
            scroll_filter=points_filter,
            with_payload=True,
            with_vectors=False,
            limit=256,
            offset=offset,
        )
        records.extend(page)
        if offset is None:
            return records


def _query_points(
    client: Any,
    vector: list[float],
    top_k: int,
    points_filter: Any,
) -> list[Any]:
    response = client.query_points(
        _collection_name(),
        query=vector,
        query_filter=points_filter,
        limit=top_k,
        with_payload=True,
        with_vectors=False,
    )
    return list(response.points)
