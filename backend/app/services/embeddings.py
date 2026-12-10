"""Расчёт эмбеддингов для чанков референсов.

Провайдер выбирается настройкой EMBEDDING_PROVIDER:

- ``api`` (по умолчанию) — запрос к OpenAI-совместимому ``/embeddings``;
- ``hash`` — локальный детерминированный эмбеддер для тестов и офлайн-разработки.
  Он НЕ является семантическим: близость отражает совпадение слов и символьных
  n-грамм, а не смысл.
"""

import hashlib
import logging
import time
from typing import Any

import httpx

from app.config import settings
from app.services.reference_index import ReferenceIndexError

logger = logging.getLogger(__name__)

BATCH_SIZE = 32
MAX_RETRIES = 2
RETRY_DELAY_SECONDS = 1.0
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
HASH_DIMENSION = 256
HASH_MIN_NGRAM = 3
HASH_MAX_NGRAM = 4
HASH_WORD_WEIGHT = 1.0
HASH_NGRAM_WEIGHT = 0.5

# Транспорт httpx для тестов: настоящую сеть подменяют через monkeypatch.
HTTP_TRANSPORT: httpx.BaseTransport | None = None


def embed(texts: list[str]) -> list[list[float]]:
    """Посчитать эмбеддинги батчами и вернуть их в порядке входных текстов."""
    if not texts:
        return []
    provider = (settings.embedding_provider or "api").strip().lower()
    if provider == "hash":
        return [_hash_embedding(text) for text in texts]
    if provider != "api":
        raise ReferenceIndexError(
            f"Неизвестный провайдер эмбеддингов: {provider}. "
            "Допустимы api и hash."
        )
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start : start + BATCH_SIZE]
        vectors.extend(_embed_api(batch))
    return vectors


def _embed_api(texts: list[str]) -> list[list[float]]:
    """Запросить эмбеддинги у OpenAI-совместимого провайдера."""
    api_key = settings.embedding_api_key or settings.ai_api_key
    if not api_key:
        raise ReferenceIndexError(
            "Модель эмбеддингов не настроена: задайте EMBEDDING_API_KEY или AI_API_KEY."
        )
    base_url = (settings.embedding_base_url or settings.ai_base_url).rstrip("/")
    url = f"{base_url}/embeddings"
    payload = {"model": settings.ai_embedding_model, "input": texts}
    headers = {"Authorization": f"Bearer {api_key}"}
    response = _post_with_retries(url, payload, headers)
    try:
        data = response.json()["data"]
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        vectors = [item["embedding"] for item in ordered]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.error(
            "Embedding provider returned unexpected payload: error=%s",
            type(exc).__name__,
        )
        raise ReferenceIndexError(
            "Сервис эмбеддингов вернул неожиданный ответ."
        ) from exc
    if len(vectors) != len(texts) or not all(
        isinstance(vector, list) and vector for vector in vectors
    ):
        logger.error(
            "Embedding provider returned wrong vectors count: expected=%s got=%s",
            len(texts),
            len(vectors),
        )
        raise ReferenceIndexError("Сервис эмбеддингов вернул неверное число векторов.")
    for vector in vectors:
        if not all(isinstance(value, (int, float)) for value in vector):
            raise ReferenceIndexError("Сервис эмбеддингов вернул неверный формат вектора.")
    return [[float(value) for value in vector] for vector in vectors]


def _post_with_retries(
    url: str, payload: dict[str, Any], headers: dict[str, str]
) -> httpx.Response:
    """POST с повторами на 429, 5xx и сетевые ошибки."""
    attempt = 0
    while True:
        try:
            with httpx.Client(
                timeout=settings.ai_timeout_seconds,
                transport=HTTP_TRANSPORT,
            ) as client:
                response = client.post(url, json=payload, headers=headers)
            if response.status_code in RETRYABLE_STATUS_CODES:
                if attempt < MAX_RETRIES:
                    attempt += 1
                    _sleep_before_retry(attempt)
                    continue
                logger.error(
                    "Embedding provider returned HTTP %s after retries",
                    response.status_code,
                )
                raise ReferenceIndexError(
                    "Сервис эмбеддингов временно недоступен "
                    f"(HTTP {response.status_code})."
                )
            response.raise_for_status()
            return response
        except httpx.TimeoutException as exc:
            if attempt < MAX_RETRIES:
                attempt += 1
                _sleep_before_retry(attempt)
                continue
            logger.error("Embedding provider timed out: error=%s", type(exc).__name__)
            raise ReferenceIndexError("Сервис эмбеддингов не ответил вовремя.") from exc
        except httpx.HTTPStatusError as exc:
            logger.error(
                "Embedding provider returned HTTP error: status=%s",
                exc.response.status_code,
            )
            raise ReferenceIndexError(
                "Сервис эмбеддингов вернул ошибку "
                f"HTTP {exc.response.status_code}."
            ) from exc
        except httpx.HTTPError as exc:
            if attempt < MAX_RETRIES:
                attempt += 1
                _sleep_before_retry(attempt)
                continue
            logger.error("Embedding request failed: error=%s", type(exc).__name__)
            raise ReferenceIndexError(
                "Не удалось обратиться к сервису эмбеддингов."
            ) from exc


def _sleep_before_retry(attempt: int) -> None:
    time.sleep(RETRY_DELAY_SECONDS * attempt)


def _hash_embedding(text: str) -> list[float]:
    """Локальный хэшированный эмбеддинг: слова и символьные n-граммы.

    Это заглушка для тестов и офлайн-разработки, а не семантический вектор:
    близость считается по общим словам и кускам слов.
    """
    vector = [0.0] * HASH_DIMENSION
    normalized = " ".join((text or "").lower().split())
    for word in normalized.split():
        _add_feature(vector, f"w:{word}", HASH_WORD_WEIGHT)
    compact = normalized.replace(" ", "")
    for size in range(HASH_MIN_NGRAM, HASH_MAX_NGRAM + 1):
        for start in range(0, max(0, len(compact) - size + 1)):
            _add_feature(vector, f"n:{compact[start : start + size]}", HASH_NGRAM_WEIGHT)
    norm = sum(value * value for value in vector) ** 0.5
    if norm == 0:
        return vector
    return [value / norm for value in vector]


def _add_feature(vector: list[float], feature: str, weight: float) -> None:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    position = int.from_bytes(digest[:4], "big") % HASH_DIMENSION
    sign = 1.0 if digest[4] % 2 == 0 else -1.0
    vector[position] += sign * weight
