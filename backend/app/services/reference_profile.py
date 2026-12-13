"""Профиль рифмовки и манеры референсного текста.

Разбор русского текста песни без LLM и без сети: сколько секций и строк,
сколько слогов в строке, как строятся рифмы и какие слова чаще повторяются.
Профиль компактный (JSON, `version: 1`): его кладут в промпт генерации и
показывают пользователю на странице референса.

Служебные строки в квадратных скобках (`[Verse 1]`, `[Припев: A.V.G]`) не
считаются строками текста и вместе с пустыми строками служат границей секций.

Рифма считается приближённо, без словаря ударений. Ключ рифмы — хвост слова
от последней гласной; хвосты сравниваются с учётом оглушения конечной
согласной и мягкого знака: «груз» и «держусь» дают общий ключ «ус», «таю» и
«краю» — «аю». Если слово кончается на голую гласную, ключ расширяется до
предыдущей гласной: иначе любые два слова на «-о» или «-ы» сошли бы за
рифму. Многосложной (женской) считается рифма, у которой совпадает хвост и
от предпоследней гласной. Внутренняя рифма — два разных слова строки с общим
ключом (в том числе слово перед запятой и слово в конце строки). Без
ударений часть неточных и диалектных рифм не распознаётся, а редкие
случайные совпадения могут сойти за рифму: для описания манеры этого
достаточно, построчная разметка текста здесь не нужна.

Слог — гласная (правило из `services/quality.py`, плюс латинские гласные:
иначе строки на английском давали бы ноль слогов). Служебные слова берутся
из стоп-листа `services/quality.py`, чтобы не держать два списка.
"""

import logging
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.models import ReferenceText
from app.services.quality import STOP_WORDS, VOWELS
from app.services.similarity import MARKER_RE, normalize_line

logger = logging.getLogger(__name__)

PROFILE_VERSION = 1
MAX_EXAMPLES = 8
MAX_TOP_WORDS = 12
MAX_SUMMARY_CHARS = 500
MIN_RHYME_WORD_LENGTH = 3
MIN_TOP_WORD_LENGTH = 3
BLOCK_SIZE = 4
MIN_BLOCK_SCORE = 0.5

SCHEME_ORDER: tuple[str, ...] = ("AABB", "ABAB", "ABBA", "ABCB", "free")
SCHEME_PAIRS: dict[str, tuple[tuple[int, int], ...]] = {
    "AABB": ((0, 1), (2, 3)),
    "ABAB": ((0, 2), (1, 3)),
    "ABBA": ((0, 3), (1, 2)),
    "ABCB": ((1, 3),),
}
SCHEME_LABELS: dict[str, str] = {
    "AABB": "парная",
    "ABAB": "перекрёстная",
    "ABBA": "опоясывающая",
    "ABCB": "холостая",
    "free": "свободная",
}
VOWEL_CHARS = VOWELS | frozenset("aeiouy")
DEVOICED = {"б": "п", "в": "ф", "г": "к", "д": "т", "ж": "ш", "з": "с"}


def build_profile(text: str) -> dict[str, Any]:
    """Профиль рифмовки и манеры по тексту песни.

    Пустой текст или текст из одних пометок даёт безопасный профиль: нули,
    пустые списки и пустую сводку вместо исключения.
    """
    sections = _split_sections(text or "")
    lines = [line for section in sections for line in section]
    schemes = _scheme_counts(sections)
    rhymes = _rhyme_shares(sections, len(lines))
    profile: dict[str, Any] = {
        "version": PROFILE_VERSION,
        "sections": len(sections),
        "lines": len(lines),
        "avg_lines_per_section": (
            round(len(lines) / len(sections), 1) if sections else 0.0
        ),
        "syllables": _syllable_stats(lines),
        "rhyme": {
            "dominant_scheme": _dominant_scheme(schemes),
            "schemes": schemes,
            "rhymed_line_share": rhymes["rhymed_line_share"],
            "multi_syllable_share": rhymes["multi_syllable_share"],
            "internal_rhyme_share": rhymes["internal_rhyme_share"],
            "examples": _rhyme_examples(sections),
        },
        "lexicon": _lexicon(lines),
        "summary": "",
    }
    profile["summary"] = _summary(profile)
    return profile


def profile_summary(profile: dict[str, Any] | None) -> str:
    """Сводка профиля для промпта; пустая строка, если профиля ещё нет."""
    if not profile:
        return ""
    summary = profile.get("summary")
    return summary if isinstance(summary, str) else ""


def ensure_profile(db: Session, ref: ReferenceText) -> dict[str, Any] | None:
    """Профиль референса; при необходимости строится и сохраняется в БД.

    Ленивая достройка для референсов, сохранённых до появления профиля:
    пустой профиль считается по тексту и сразу пишется в `reference_texts`.
    Пустой текст даёт None, сбой разбора — None и предупреждение в лог.
    """
    if ref.style_profile:
        return ref.style_profile
    text = (ref.text or "").strip()
    if not text:
        return None
    try:
        profile = build_profile(text)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Reference style profile failed for text %s: %s",
            ref.id,
            type(exc).__name__,
        )
        return None
    ref.style_profile = profile
    db.commit()
    db.refresh(ref)
    return profile


def _split_sections(text: str) -> list[list[str]]:
    """Секции текста: границы — пометки в скобках и пустые строки."""
    sections: list[list[str]] = []
    current: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or MARKER_RE.fullmatch(line):
            if current:
                sections.append(current)
                current = []
            continue
        current.append(line)
    if current:
        sections.append(current)
    return sections


def _syllable_stats(lines: list[str]) -> dict[str, int | float]:
    counts = [_count_syllables(line) for line in lines]
    if not counts:
        return {"mean": 0, "min": 0, "max": 0}
    return {
        "mean": round(sum(counts) / len(counts), 1),
        "min": min(counts),
        "max": max(counts),
    }


def _count_syllables(line: str) -> int:
    """Слог — гласная, как в `services/quality.py`; латинские гласные тоже считаются."""
    return sum(1 for char in line.lower() if char in VOWEL_CHARS)


def _scheme_counts(sections: list[list[str]]) -> dict[str, int]:
    """Сколько секций приходится на каждую схему; нулевые не попадают."""
    counts = Counter(_section_scheme(lines) for lines in sections)
    return {scheme: counts[scheme] for scheme in SCHEME_ORDER if counts[scheme]}


def _dominant_scheme(counts: dict[str, int]) -> str:
    if not counts:
        return "free"
    return min(counts, key=lambda scheme: (-counts[scheme], SCHEME_ORDER.index(scheme)))


def _section_scheme(lines: list[str]) -> str:
    """Схема секции: преобладающая схема четвёрок строк."""
    words = [_last_word(line) for line in lines]
    votes = [
        _block_scheme(words[start : start + BLOCK_SIZE])
        for start in range(0, len(words), BLOCK_SIZE)
    ]
    if not votes:
        return "free"
    counts = Counter(votes)
    return min(counts, key=lambda scheme: (-counts[scheme], SCHEME_ORDER.index(scheme)))


def _block_scheme(words: list[str]) -> str:
    """Схема блока до четырёх строк; без рифм или при доле ниже порога — free."""
    best_scheme = "free"
    best_score = 0.0
    for scheme in SCHEME_ORDER[:-1]:
        pairs = [
            (first, second)
            for first, second in SCHEME_PAIRS[scheme]
            if second < len(words)
        ]
        if not pairs:
            continue
        hits = sum(
            1 for first, second in pairs if _pair_rhymes(words[first], words[second])
        )
        score = hits / len(pairs)
        if score >= MIN_BLOCK_SCORE and score > best_score:
            best_scheme, best_score = scheme, score
    return best_scheme


def _rhyme_shares(sections: list[list[str]], lines_count: int) -> dict[str, float]:
    """Доли: строки с рифмой, многосложные рифмы, строки с внутренней рифмой.

    Многосложные считаются среди всех найденных рифм, включая внутренние:
    иначе сводка говорит «0% многосложных», пока в примерах стоит
    многосложная внутренняя рифма.
    """
    rhymed_lines = 0
    pairs = 0
    multi = 0
    internal_lines = 0
    for lines in sections:
        words = [_last_word(line) for line in lines]
        rhymed: set[int] = set()
        for first in range(len(words)):
            for second in range(first + 1, len(words)):
                if not _pair_rhymes(words[first], words[second]):
                    continue
                pairs += 1
                rhymed.update((first, second))
                if _rhyme_syllables(words[first], words[second]) > 1:
                    multi += 1
        rhymed_lines += len(rhymed)
        for line in lines:
            internal = _internal_rhyme_pairs(line)
            if internal:
                internal_lines += 1
            pairs += len(internal)
            multi += sum(
                1 for first, second in internal if _rhyme_syllables(first, second) > 1
            )
    if not lines_count:
        return {
            "rhymed_line_share": 0.0,
            "multi_syllable_share": 0.0,
            "internal_rhyme_share": 0.0,
        }
    return {
        "rhymed_line_share": round(rhymed_lines / lines_count, 2),
        "multi_syllable_share": round(multi / pairs, 2) if pairs else 0.0,
        "internal_rhyme_share": round(internal_lines / lines_count, 2),
    }


def _rhyme_examples(sections: list[list[str]]) -> list[list[str]]:
    """До восьми пар рифмующихся слов, сначала самые составные.

    Рифма в концах строк весит больше внутренней, многосложная — больше
    мужской. Внутренние рифмы берутся только многосложные: одиночное
    совпадение внутри длинной строки слишком часто оказывается случайным.
    """
    candidates: list[tuple[int, int, str, str]] = []
    position = 0
    for lines in sections:
        words = [_last_word(line) for line in lines]
        for first in range(len(words)):
            for second in range(first + 1, len(words)):
                if not _pair_rhymes(words[first], words[second]):
                    continue
                weight = 2 * _rhyme_syllables(words[first], words[second]) + 1
                candidates.append((-weight, position, words[first], words[second]))
                position += 1
        for line in lines:
            for first, second in _internal_rhyme_pairs(line):
                syllables = _rhyme_syllables(first, second)
                if syllables < 2:
                    continue
                candidates.append((-2 * syllables, position, first, second))
                position += 1
    candidates.sort(key=lambda item: (item[0], item[1]))
    examples: list[list[str]] = []
    used: set[str] = set()
    for _, _, first, second in candidates:
        if first in used or second in used:
            continue
        examples.append([first, second])
        used.update((first, second))
        if len(examples) >= MAX_EXAMPLES:
            break
    return examples


def _internal_rhyme_pairs(line: str) -> list[tuple[str, str]]:
    """Пары слов строки с общим ключом рифмы, включая слово перед запятой."""
    words = normalize_line(line).split()
    pairs: list[tuple[str, str]] = []
    for first in range(len(words) - 1):
        for second in range(first + 1, len(words)):
            if _pair_rhymes(words[first], words[second]):
                pairs.append((words[first], words[second]))
    return pairs


def _lexicon(lines: list[str]) -> dict[str, Any]:
    """Частые значимые слова и доля уникальных среди них."""
    words = [word for line in lines for word in normalize_line(line).split()]
    meaningful = [
        word
        for word in words
        if len(word) >= MIN_TOP_WORD_LENGTH and word not in STOP_WORDS
    ]
    if not meaningful:
        return {"top_words": [], "unique_ratio": 0.0}
    counts = Counter(meaningful)
    return {
        "top_words": [word for word, _ in counts.most_common(MAX_TOP_WORDS)],
        "unique_ratio": round(len(counts) / len(meaningful), 2),
    }


def _pair_rhymes(first: str, second: str) -> bool:
    """Рифмуются ли два слова: разные слова, не короче порога, общий ключ."""
    if not first or not second or first == second:
        return False
    if len(first) < MIN_RHYME_WORD_LENGTH or len(second) < MIN_RHYME_WORD_LENGTH:
        return False
    return _rhyme_key(first) == _rhyme_key(second)


def _rhyme_key(word: str) -> str:
    """Ключ рифмы: хвост от последней гласной.

    Если в хвосте нет согласной (слово кончается на голую гласную), ключ
    расширяется до предыдущей гласной: иначе любые два слова на «-о» или «-ы»
    считались бы рифмой.
    """
    index = _vowel_index(word, 0)
    if index < 0:
        return _final_tail(word[-2:])
    tail = _final_tail(word[index:])
    if not any(char not in VOWEL_CHARS for char in tail):
        previous = _vowel_index(word, 1)
        if previous >= 0:
            tail = _final_tail(word[previous:])
    return tail


def _rhyme_syllables(first: str, second: str) -> int:
    """Сколько слогов совпадает в рифме: 1 — мужская, 2 и больше — женская."""
    extended = _extended_tail(first)
    if extended and extended == _extended_tail(second):
        return sum(1 for char in extended if char in VOWEL_CHARS)
    return 1


def _extended_tail(word: str) -> str:
    """Хвост от предпоследней гласной; пустая строка, если гласная одна."""
    index = _vowel_index(word, 1)
    return _final_tail(word[index:]) if index >= 0 else ""


def _vowel_index(word: str, skip: int) -> int:
    """Индекс гласной с конца: 0 — последняя, 1 — предпоследняя; -1 — нет."""
    seen = 0
    for index in range(len(word) - 1, -1, -1):
        if word[index] in VOWEL_CHARS:
            if seen == skip:
                return index
            seen += 1
    return -1


def _final_tail(tail: str) -> str:
    """Хвост без мягкого знака, конечная согласная оглушена."""
    value = tail.rstrip("ьъ")
    if len(value) >= 2 and value[-1] in DEVOICED:
        return value[:-1] + DEVOICED[value[-1]]
    return value


def _last_word(line: str) -> str:
    words = normalize_line(line).split()
    return words[-1] if words else ""


def _summary(profile: dict[str, Any]) -> str:
    """Одна-две строки по-русски для промпта; без оценок и пафоса."""
    if not profile["lines"]:
        return ""
    syllables = profile["syllables"]
    rhyme = profile["rhyme"]
    scheme = rhyme["dominant_scheme"]
    parts = [
        f"Секций: {profile['sections']}, "
        f"в среднем {_number(profile['avg_lines_per_section'])} строк; "
        f"строки {syllables['min']}–{syllables['max']} слогов "
        f"(в среднем {_number(syllables['mean'])}).",
    ]
    if scheme == "free":
        parts.append("Явной схемы рифмовки нет.")
    else:
        parts.append(f"Преобладает {SCHEME_LABELS[scheme]} рифма {scheme}.")
    parts.append(
        f"{_percent(rhyme['rhymed_line_share'])} строк рифмуются, "
        f"{_percent(rhyme['multi_syllable_share'])} рифм многосложные, "
        f"внутренние рифмы в {_percent(rhyme['internal_rhyme_share'])} строк."
    )
    examples = rhyme["examples"]
    if examples:
        pairs = ", ".join(f"{first} — {second}" for first, second in examples[:4])
        parts.append(f"Примеры рифм: {pairs}.")
    top_words = profile["lexicon"]["top_words"]
    if top_words:
        parts.append(f"Частые слова: {', '.join(top_words[:6])}.")
    summary = " ".join(parts)
    if len(summary) > MAX_SUMMARY_CHARS:
        summary = summary[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"
    return summary


def _number(value: float) -> str:
    """Число для текста сводки: целое без дробной части, дробное — с запятой."""
    return str(int(value)) if float(value).is_integer() else f"{value:.1f}".replace(
        ".", ","
    )


def _percent(share: float) -> str:
    return f"{round(share * 100)}%"
