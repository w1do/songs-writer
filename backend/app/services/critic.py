"""Критик второго прохода: замечания LLM к только что сгенерированному тексту.

Детерминированные проверки (`services/quality.py`) видят механику, критик —
смысл: рифму на слух, ритм относительно соседних строк и профилей референсов,
естественность языка, попадание в манеру образцов. Критик не переписывает
текст, не хвалит и не оценивает: его ответ — список коротких замечаний, которые
уходят в одну повторную попытку генерации.

Любая ошибка провайдера или нечитаемый ответ дают пустой список: критик —
дополнение к генерации, а не её условие.
"""

import json
import logging
from typing import Any

from app.config import settings
from app.services.ai import AIServiceError, request_completion

logger = logging.getLogger(__name__)

CRITIC_SYSTEM_PROMPT = (
    "Ты критик текста песни. Задача — найти недостатки, а не переписать текст. "
    "Проверь: "
    "1) рифмы: рифмуются ли концевые слова на слух с учётом ударения и фактической "
    "рифмы от ударной гласной; отметь случайные и натянутые рифмы, одинаковые слова "
    "вместо рифмы, рифму ради рифмы с потерей смысла; "
    "2) ритм: резкие выбросы длины строки относительно соседних строк и профилей "
    "референсов; "
    "3) естественность языка: канцелярит, неестественный порядок слов, бессмысленные "
    "метафоры, повтор одной мысли разными словами; "
    "4) запрещённые слова и выражения из списка banned_terms — в любом виде и форме; "
    "5) соответствие манере референсов по их профилям rhyme_profiles. "
    "Приоритет: смысл, эмоция, естественность, ритм, рифма. Не советуй усложнять "
    "рифму ценой смысла. Не хвали, не делай общий разбор и не переписывай строки — "
    "только замечания. "
    "Ответь только JSON-объектом без пояснений: "
    '{"issues": [{"line": <номер строки в text, 1-based, или null>, '
    '"problem": "<что не так, коротко>", "fix": "<как исправить, коротко>"}]}. '
    "Пустой список issues означает, что замечаний нет. "
    "Не больше пяти замечаний, каждое до 200 знаков."
)

CRITIC_RETRY_NOTE = (
    "Замечания к предыдущему варианту. Исправь их, не теряя смысла и не "
    "подгоняя окончания под рифму:"
)
CRITIC_TEMPERATURE = 0.2
MAX_ISSUES = 5
MAX_ISSUE_CHARS = 200


def critique_text(
    text: str,
    *,
    rhyme_profile_summaries: list[str] | None = None,
    banned_terms: list[str] | None = None,
    request_note: str | None = None,
) -> list[str]:
    """Замечания критика к тексту: короткие строки для повторной попытки.

    Один вызов модели при температуре CRITIC_TEMPERATURE. Пустой список —
    поводов для ретрая нет либо критик недоступен.
    """
    value = (text or "").strip()
    if not value:
        return []
    payload = {
        "text": value,
        "banned_terms": [term for term in (banned_terms or []) if term.strip()],
        "rhyme_profiles": [
            summary for summary in (rhyme_profile_summaries or []) if summary.strip()
        ],
        "request": (request_note or "").strip() or None,
    }
    try:
        content = request_completion(
            CRITIC_SYSTEM_PROMPT,
            json.dumps(payload, ensure_ascii=False),
            model=settings.ai_critic_model or settings.ai_model,
            temperature=CRITIC_TEMPERATURE,
            timeout_seconds=settings.ai_critic_timeout,
        )
    except AIServiceError as exc:
        logger.warning("AI critic skipped: %s", exc)
        return []
    return parse_critique(content)


def parse_critique(content: str) -> list[str]:
    """Разобрать ответ критика: не больше MAX_ISSUES замечаний по MAX_ISSUE_CHARS.

    Нечитаемый ответ, отсутствие поля issues и элементы не по схеме просто
    отбрасываются: критик не должен ломать генерацию.
    """
    data = _load_json(content)
    if not isinstance(data, dict):
        return []
    issues = data.get("issues")
    if not isinstance(issues, list):
        return []
    notes: list[str] = []
    for item in issues:
        note = _issue_note(item)
        if note and note not in notes:
            notes.append(note)
        if len(notes) >= MAX_ISSUES:
            break
    return notes


def build_critic_retry_note(notes: list[str]) -> str:
    """Указание для повторной попытки с замечаниями критика."""
    lines = "\n".join(f"- {note}" for note in notes)
    return f"{CRITIC_RETRY_NOTE}\n{lines}"


def _issue_note(item: Any) -> str:
    """Одно замечание строкой: номер строки, проблема и как исправить."""
    if not isinstance(item, dict):
        return ""
    problem = _short_text(item.get("problem"))
    fix = _short_text(item.get("fix"))
    if not problem and not fix:
        return ""
    body = f"{problem} — {fix}" if problem and fix else problem or fix
    number = _line_number(item.get("line"))
    note = f"строка {number}: {body}" if number is not None else body
    return _cut(note, MAX_ISSUE_CHARS)


def _short_text(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def _line_number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def _cut(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _load_json(content: str) -> Any:
    """JSON из ответа модели: как есть, из блока ``` или из первого объекта."""
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text, strict=False)
    except ValueError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        logger.warning("AI critic response is not JSON: length=%s", len(content or ""))
        return None
    try:
        return json.loads(text[start : end + 1], strict=False)
    except ValueError:
        logger.warning("AI critic response is not JSON: length=%s", len(content or ""))
        return None
