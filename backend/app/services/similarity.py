"""Поиск скопированных строк референсов в сгенерированном тексте."""

import re
from difflib import SequenceMatcher

MARKER_RE = re.compile(r"\[[^\]]*\]")
PUNCTUATION_RE = re.compile(r"[^\w\s]+", re.UNICODE)
SPACE_RE = re.compile(r"\s+")


def find_copied_lines(
    generated: str,
    fragments: list[str],
    *,
    min_words: int = 5,
    ratio: float = 0.88,
) -> list[str]:
    """Вернуть строки сгенерированного текста, копирующие строки референсов.

    Сравнение идёт по нормализованным строкам: нижний регистр, ё→е, без
    пунктуации и пометок вида [Припев], со схлопнутыми пробелами. Строка
    считается скопированной, если строка референса целиком входит в неё или
    наоборот, либо сходство SequenceMatcher не ниже ratio. Строки короче
    min_words слов не считаются копированием: это штампы вроде «я иду вперёд».
    """
    if not generated or not fragments:
        return []
    threshold = max(1, min_words)
    reference_lines = [
        normalized
        for fragment in fragments
        for normalized in (
            normalize_line(line) for line in (fragment or "").splitlines()
        )
        if _word_count(normalized) >= threshold
    ]
    if not reference_lines:
        return []
    copied: list[str] = []
    seen: set[str] = set()
    for line in generated.splitlines():
        original = line.strip()
        if not original:
            continue
        normalized = normalize_line(original)
        if _word_count(normalized) < threshold:
            continue
        if normalized in seen:
            continue
        if any(_is_copy(normalized, reference, ratio) for reference in reference_lines):
            seen.add(normalized)
            copied.append(original)
    return copied


def _is_copy(generated: str, reference: str, ratio: float) -> bool:
    if reference in generated or generated in reference:
        return True
    matcher = SequenceMatcher(None, generated, reference)
    if matcher.real_quick_ratio() < ratio or matcher.quick_ratio() < ratio:
        return False
    return matcher.ratio() >= ratio


def normalize_line(line: str) -> str:
    """Нижний регистр, ё→е, без пунктуации и пометок, пробелы схлопнуты."""
    text = MARKER_RE.sub(" ", line).lower().replace("ё", "е")
    text = PUNCTUATION_RE.sub(" ", text)
    return SPACE_RE.sub(" ", text).strip()


def _word_count(normalized: str) -> int:
    return len(normalized.split())
