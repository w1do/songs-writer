"""Механические проверки сгенерированного текста.

Детектор ловит то, что видно без разбора смысла: саморифму, одно и то же слово
в концах строк, дословный повтор строки, одинаковые зачины, тавтологию и слова
из жёсткого списка запрещённых (`banned_word`). Если в пресете заданы схема
рифмовки или диапазон слогов, добавляются проверки `rhyme_scheme_mismatch` и
`syllable_out_of_range`: без настроек они не работают.
Замечания идут в повторную попытку генерации и в поле quality_warnings ответа,
но ничего не блокируют: окончательное решение всегда за пользователем.

Строки нумеруются по порядку текстовых строк без учёта пометок вида [CHORUS]
и пустых строк. Каждый элемент списка на входе — отдельный вариант ответа:
варианты проверяются независимо, их строки не считаются повтором друг друга.
"""

import re
from typing import Any, NamedTuple

from app.services.similarity import MARKER_RE, normalize_line

CODE_LABELS: dict[str, str] = {
    "banned_word": "запрещённое слово",
    "self_rhyme": "саморифма",
    "repeated_last_word": "одно слово в конце строк",
    "repeated_line": "повтор строки",
    "same_line_start": "одинаковые зачины",
    "tautology": "повтор слова",
    "rhyme_scheme_mismatch": "не та схема рифмовки",
    "syllable_out_of_range": "слоги вне диапазона",
}

QUALITY_RETRY_NOTE = (
    "В предыдущем ответе есть недочёты по тексту. Перепиши затронутые строки, "
    "не подгоняя окончания под рифму и не теряя смысл:"
)
RETRY_LIMIT = 5

BANNED_SPLIT_RE = re.compile(r"[,;\n]+")
BANNED_MIN_TERM_LENGTH = 4
BANNED_MIN_STEM_LENGTH = 3
LATIN_WORD_RE = re.compile(r"^[a-z]")
FIRST_PRIORITY_CODES = frozenset({"banned_word"})
BANNED_ENDINGS = (
    "ться",
    "ыми",
    "ими",
    "ого",
    "его",
    "ому",
    "ему",
    "ами",
    "ями",
    "ешь",
    "ишь",
    "ете",
    "ите",
    "ой",
    "ей",
    "ый",
    "ий",
    "ая",
    "яя",
    "ое",
    "ее",
    "ые",
    "ие",
    "ую",
    "юю",
    "ым",
    "им",
    "ых",
    "их",
    "ом",
    "ем",
    "ам",
    "ям",
    "ах",
    "ях",
    "ов",
    "ев",
    "ью",
    "ею",
    "ою",
    "ся",
    "сь",
    "ли",
    "ла",
    "ло",
    "ет",
    "ют",
    "ут",
    "ит",
    "ат",
    "ят",
    "ть",
    "а",
    "я",
    "у",
    "ю",
    "е",
    "и",
    "ы",
    "о",
    "ь",
    "л",
)
BANNED_FORM_ENDINGS = ("", *BANNED_ENDINGS)

CHORUS_MARKERS = ("chorus", "припев")
MIN_WORD_LENGTH = 3
VOWELS = frozenset("аеёиоуыэюя")
ENDINGS = (
    "ого",
    "его",
    "ому",
    "ему",
    "ыми",
    "ими",
    "ами",
    "ями",
    "ах",
    "ях",
    "ов",
    "ев",
    "ью",
    "ия",
    "ие",
    "ые",
    "ая",
    "яя",
    "ой",
    "ей",
    "ый",
    "ий",
    "ую",
    "юю",
    "ом",
    "ем",
    "ам",
    "ям",
    "а",
    "я",
    "о",
    "е",
    "ы",
    "и",
    "у",
    "ю",
    "ь",
    "й",
)
STOP_WORDS = frozenset(
    {
        "а",
        "без",
        "бы",
        "был",
        "была",
        "были",
        "было",
        "быть",
        "будет",
        "буду",
        "будут",
        "будешь",
        "будто",
        "вас",
        "ваш",
        "ваша",
        "ваши",
        "ведь",
        "весь",
        "вот",
        "вон",
        "все",
        "всё",
        "вы",
        "где",
        "да",
        "даже",
        "для",
        "до",
        "его",
        "ее",
        "её",
        "ей",
        "ему",
        "если",
        "есть",
        "ещё",
        "же",
        "за",
        "здесь",
        "и",
        "из",
        "или",
        "им",
        "их",
        "к",
        "как",
        "ко",
        "когда",
        "кто",
        "ли",
        "либо",
        "между",
        "меня",
        "мне",
        "мной",
        "мое",
        "моё",
        "мои",
        "мой",
        "моя",
        "мы",
        "на",
        "над",
        "нам",
        "нас",
        "наш",
        "наша",
        "наши",
        "не",
        "него",
        "нее",
        "неё",
        "ней",
        "нельзя",
        "ни",
        "них",
        "но",
        "ну",
        "о",
        "об",
        "обо",
        "около",
        "он",
        "она",
        "они",
        "оно",
        "от",
        "ото",
        "перед",
        "по",
        "под",
        "после",
        "потом",
        "при",
        "про",
        "прямо",
        "себе",
        "себя",
        "с",
        "со",
        "собой",
        "свои",
        "свой",
        "своя",
        "так",
        "также",
        "там",
        "твой",
        "те",
        "тебе",
        "тебя",
        "тем",
        "теперь",
        "то",
        "тогда",
        "тоже",
        "тот",
        "тут",
        "ты",
        "у",
        "уж",
        "уже",
        "чего",
        "чей",
        "чем",
        "чему",
        "через",
        "что",
        "чтобы",
        "эта",
        "эти",
        "этим",
        "это",
        "этот",
        "эту",
        "я",
    }
)


def analyze_lines(
    value: str | list[str],
    *,
    rhyme_scheme: str | None = None,
    syllables_range: tuple[int, int] | None = None,
    banned_terms: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Замечания по тексту: [{"code", "lines", "detail"}, ...].

    value — текст песни или список вариантов. Прогоняются все проверки, если
    замечаний нет — пустой список.

    rhyme_scheme — схема вида "AABB": строки одной буквы-группы должны
    рифмоваться между собой. syllables_range — допустимое число слогов в
    строке (слог — гласная). Без этих настроек обе проверки не запускаются.

    banned_terms — термины жёсткого списка (уже разобранные
    `parse_banned_terms`): русское слово совпадает с термином, если равно его
    основе или основе с типичным окончанием из BANNED_ENDINGS — падежи и числа
    ловятся, смена основы вроде «любить»/«люблю» — нет; см. `_banned_word`.
    Замечания о запрещённых словах идут первыми.
    """
    scheme = _scheme_letters(rhyme_scheme)
    patterns = _banned_patterns(banned_terms)
    documents = _parse(value)
    issues: list[dict[str, Any]] = []
    for blocks in documents:
        for _, lines in blocks:
            issues.extend(_block_issues(lines, scheme, syllables_range, patterns))
        issues.extend(_repeated_line_issues(blocks))
    issues.sort(
        key=lambda issue: (
            issue["code"] not in FIRST_PRIORITY_CODES,
            issue["lines"][0] if issue["lines"] else 0,
            issue["code"],
        )
    )
    return issues


def parse_banned_terms(text: str) -> list[str]:
    """Термины жёсткого списка из текста правила.

    Разделители — запятая, точка с запятой и перенос строки; выражение из
    нескольких слов считается одним термином. Термины приводятся к нижнему
    регистру с «ё» → «е», пустые и повторы отбрасываются, порядок сохраняется.
    """
    terms: list[str] = []
    for part in BANNED_SPLIT_RE.split(text or ""):
        term = normalize_line(part)
        if term and term not in terms:
            terms.append(term)
    return terms


def build_quality_retry_note(issues: list[dict[str, Any]]) -> str:
    """Указание для повторной попытки: какие недочёты поправить."""
    lines = [
        f"- {CODE_LABELS.get(issue['code'], issue['code'])}: {issue['detail']}"
        for issue in issues[:RETRY_LIMIT]
    ]
    return f"{QUALITY_RETRY_NOTE}\n" + "\n".join(lines)


def numbered_lines(value: str | list[str]) -> list[tuple[int, str]]:
    """Строки текста с теми же номерами, что стоят в замечаниях детектора."""
    return [
        (number, text)
        for blocks in _parse(value)
        for _, lines in blocks
        for number, text, _ in lines
    ]


def _parse(
    value: str | list[str],
) -> list[list[tuple[bool, list[tuple[int, str, list[str]]]]]]:
    """Разложить варианты на блоки: (признак припева, [(номер, текст, слова)])."""
    if isinstance(value, str):
        documents = [value]
    else:
        documents = [item for item in value if isinstance(item, str)]
    parsed: list[list[tuple[bool, list[tuple[int, str, list[str]]]]]] = []
    number = 0
    for document in documents:
        blocks: list[tuple[bool, list[tuple[int, str, list[str]]]]] = [(False, [])]
        for raw_line in document.splitlines():
            text = raw_line.strip()
            if not text:
                continue
            if MARKER_RE.fullmatch(text):
                blocks.append((_is_chorus(text), []))
                continue
            number += 1
            blocks[-1][1].append((number, text, normalize_line(text).split()))
        parsed.append(blocks)
    return parsed


def _is_chorus(marker: str) -> bool:
    text = marker.lower().replace("ё", "е")
    return any(word in text for word in CHORUS_MARKERS)


class _BannedWord(NamedTuple):
    """Слово текста совпадает с началом `prefix` или с одной из `forms`."""

    prefix: str
    forms: frozenset[str] | None


def _block_issues(
    lines: list[tuple[int, str, list[str]]],
    scheme: str,
    syllables_range: tuple[int, int] | None,
    patterns: list[tuple[str, list[_BannedWord]]],
) -> list[dict[str, Any]]:
    return [
        *_banned_word_issues(lines, patterns),
        *_self_rhyme_issues(lines),
        *_repeated_last_word_issues(lines),
        *_same_line_start_issues(lines),
        *_tautology_issues(lines),
        *_rhyme_scheme_issues(lines, scheme),
        *_syllable_issues(lines, syllables_range),
    ]


def _banned_word_issues(
    lines: list[tuple[int, str, list[str]]],
    patterns: list[tuple[str, list[_BannedWord]]],
) -> list[dict[str, Any]]:
    """В строке нашлось слово или выражение из жёсткого списка."""
    issues: list[dict[str, Any]] = []
    for number, _, words in lines:
        for term, tokens in patterns:
            if not _contains_terms(words, tokens):
                continue
            detail = (
                f"в строке {number} использовано «{term}», перепиши строку без него"
            )
            issues.append(_issue("banned_word", [number], detail))
    return issues


def _banned_patterns(
    terms: list[str] | None,
) -> list[tuple[str, list[_BannedWord]]]:
    """Термины с формами сравнения: (термин, [_BannedWord, ...])."""
    patterns: list[tuple[str, list[_BannedWord]]] = []
    for term in terms or []:
        tokens = [_banned_word(token) for token in normalize_line(term).split()]
        if tokens:
            patterns.append((term, tokens))
    return patterns


def _banned_word(token: str) -> _BannedWord:
    """Формы, которыми слово текста совпадает с одним словом термина.

    Русское слово совпадает, если равно основе терминала или основе с типичным
    словоизменительным окончанием из BANNED_ENDINGS: «душа» даёт «душа», «души»,
    «душой», но не «душно». Слово короче четырёх букв сравнивается только
    целиком: основа «сто» из «стой» поймала бы «стоит». Латиница совпадает по
    началу слова.

    Смена основы внутри парадигмы не ловится: «любить» не совпадёт с «люблю»,
    «судьба» — с «судеб». Словарь основ здесь не заводится сознательно.
    """
    if LATIN_WORD_RE.match(token):
        return _BannedWord(token, None)
    if len(token) < BANNED_MIN_TERM_LENGTH:
        return _BannedWord("", frozenset({token}))
    stem = _banned_stem(token)
    return _BannedWord("", frozenset(stem + ending for ending in BANNED_FORM_ENDINGS))


def _banned_stem(token: str) -> str:
    """Основа термина: самое длинное окончание, оставляющее не меньше трёх букв."""
    for ending in BANNED_ENDINGS:
        if (
            token.endswith(ending)
            and len(token) - len(ending) >= BANNED_MIN_STEM_LENGTH
        ):
            return token[: -len(ending)]
    return token


def _contains_terms(words: list[str], tokens: list[_BannedWord]) -> bool:
    """Слова термина идут в строке подряд, каждое совпадает по своей основе."""
    if len(tokens) > len(words):
        return False
    for start in range(len(words) - len(tokens) + 1):
        if all(
            _token_matches(words[start + offset], token)
            for offset, token in enumerate(tokens)
        ):
            return True
    return False


def _token_matches(word: str, token: _BannedWord) -> bool:
    if token.forms is None:
        return word.startswith(token.prefix)
    return word in token.forms


def _self_rhyme_issues(
    lines: list[tuple[int, str, list[str]]],
) -> list[dict[str, Any]]:
    """Конец одной строки рифмуется с концом другой однокоренным словом."""
    last_words = [_last_word(words) for _, _, words in lines]
    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    for first, first_word in enumerate(last_words):
        for second in range(first + 1, len(last_words)):
            second_word = last_words[second]
            if not _is_candidate(first_word, second_word):
                continue
            if first_word == second_word or not _same_root(first_word, second_word):
                continue
            key = tuple(sorted({_root(first_word), _root(second_word)}))
            group = groups.setdefault(key, {"lines": set(), "words": []})
            group["lines"].update((lines[first][0], lines[second][0]))
            for word in (first_word, second_word):
                if word not in group["words"]:
                    group["words"].append(word)
    issues: list[dict[str, Any]] = []
    for group in groups.values():
        numbers = sorted(group["lines"])
        words = _quoted(group["words"])
        issues.append(
            _issue(
                "self_rhyme",
                numbers,
                f"однокоренные слова в концах строк {_numbers(numbers)}: {words}",
            )
        )
    return issues


def _repeated_last_word_issues(
    lines: list[tuple[int, str, list[str]]],
) -> list[dict[str, Any]]:
    """Одно и то же слово стоит в конце нескольких строк одного блока."""
    positions: dict[str, set[int]] = {}
    for number, _, words in lines:
        word = _last_word(words)
        if len(word) < 2:
            continue
        positions.setdefault(word, set()).add(number)
    issues: list[dict[str, Any]] = []
    for word, numbers in positions.items():
        if len(numbers) < 2:
            continue
        ordered = sorted(numbers)
        issues.append(
            _issue(
                "repeated_last_word",
                ordered,
                f"слово «{word}» завершает строки {_numbers(ordered)}",
            )
        )
    return issues


def _repeated_line_issues(
    blocks: list[tuple[bool, list[tuple[int, str, list[str]]]]],
) -> list[dict[str, Any]]:
    """Строка дословно повторяется вне припева."""
    occurrences: dict[str, dict[str, Any]] = {}
    for chorus, lines in blocks:
        for number, text, words in lines:
            normalized = " ".join(words)
            if len(words) < 2:
                continue
            entry = occurrences.setdefault(
                normalized, {"text": text, "lines": set(), "chorus": False}
            )
            entry["lines"].add(number)
            entry["chorus"] = entry["chorus"] or chorus
    issues: list[dict[str, Any]] = []
    for entry in occurrences.values():
        if entry["chorus"] or len(entry["lines"]) < 2:
            continue
        numbers = sorted(entry["lines"])
        issues.append(
            _issue(
                "repeated_line",
                numbers,
                f"строка «{entry['text']}» повторяется дословно: строки "
                f"{_numbers(numbers)}",
            )
        )
    return issues


def _same_line_start_issues(
    lines: list[tuple[int, str, list[str]]],
) -> list[dict[str, Any]]:
    """Две строки подряд или три строки блока начинаются одним словом."""
    starts = [_first_word(words) for _, _, words in lines]
    flagged: dict[str, set[int]] = {}
    for index in range(1, len(lines)):
        word = starts[index]
        if word and word == starts[index - 1]:
            flagged.setdefault(word, set()).update(
                (lines[index - 1][0], lines[index][0])
            )
    positions: dict[str, set[int]] = {}
    for (number, _, _), word in zip(lines, starts, strict=True):
        if word:
            positions.setdefault(word, set()).add(number)
    for word, numbers in positions.items():
        if len(numbers) >= 3:
            flagged.setdefault(word, set()).update(numbers)
    issues: list[dict[str, Any]] = []
    for word, numbers in flagged.items():
        ordered = sorted(numbers)
        issues.append(
            _issue(
                "same_line_start",
                ordered,
                f"строки {_numbers(ordered)} начинаются со слова «{word}»",
            )
        )
    return issues


def _tautology_issues(
    lines: list[tuple[int, str, list[str]]],
) -> list[dict[str, Any]]:
    """Знаменательное слово звучит в блоке три раза и больше."""
    positions: dict[str, list[int]] = {}
    for number, _, words in lines:
        for word in words:
            if len(word) < MIN_WORD_LENGTH or word in STOP_WORDS:
                continue
            positions.setdefault(word, []).append(number)
    issues: list[dict[str, Any]] = []
    for word, numbers in positions.items():
        if len(numbers) < 3:
            continue
        ordered = sorted(set(numbers))
        issues.append(
            _issue(
                "tautology",
                ordered,
                f"слово «{word}» повторяется в блоке слишком часто: {len(numbers)}",
            )
        )
    return issues


def _rhyme_scheme_issues(
    lines: list[tuple[int, str, list[str]]], scheme: str
) -> list[dict[str, Any]]:
    """Конец строк одной группы схемы не рифмуется с первой строкой группы."""
    if not scheme:
        return []
    groups: dict[str, list[tuple[int, str]]] = {}
    for index, (number, _, words) in enumerate(lines):
        word = _last_word(words)
        if not word:
            continue
        groups.setdefault(scheme[index % len(scheme)], []).append((number, word))
    issues: list[dict[str, Any]] = []
    for group in groups.values():
        reference_number, reference_word = group[0]
        mismatched = [
            (number, word)
            for number, word in group[1:]
            if not _rhymes(reference_word, word)
        ]
        if not mismatched:
            continue
        numbers = sorted([reference_number] + [number for number, _ in mismatched])
        pairs = "; ".join(
            f"«{reference_word}» и «{word}»" for _, word in mismatched
        )
        issues.append(
            _issue(
                "rhyme_scheme_mismatch",
                numbers,
                f"схема {scheme}: строки {_numbers(numbers)} не рифмуются ({pairs})",
            )
        )
    return issues


def _syllable_issues(
    lines: list[tuple[int, str, list[str]]],
    syllables_range: tuple[int, int] | None,
) -> list[dict[str, Any]]:
    """Строка не укладывается в заданный диапазон слогов."""
    if syllables_range is None:
        return []
    low, high = syllables_range
    issues: list[dict[str, Any]] = []
    for number, _, words in lines:
        count = _syllables(words)
        if low <= count <= high:
            continue
        issues.append(
            _issue(
                "syllable_out_of_range",
                [number],
                f"в строке {number} слогов: {count}, "
                f"допустимо от {low} до {high}",
            )
        )
    return issues


def _scheme_letters(scheme: str | None) -> str:
    """Схема из латинских букв; "free" и мусор отключают проверку."""
    if not scheme:
        return ""
    value = scheme.strip().upper()
    if value == "FREE" or len(value) < 2 or not value.isalpha():
        return ""
    return value


def _rhymes(first: str, second: str) -> bool:
    """Грубая рифма: совпадение от последней гласной до конца слова."""
    if first == second:
        return True
    return _rhyme_key(first) == _rhyme_key(second)


def _rhyme_key(word: str) -> str:
    for index in range(len(word) - 1, -1, -1):
        if word[index] in VOWELS:
            return word[index:]
    return word


def _syllables(words: list[str]) -> int:
    return sum(1 for word in words for char in word if char in VOWELS)


def _is_candidate(first: str, second: str) -> bool:
    return all(len(word) >= MIN_WORD_LENGTH for word in (first, second))


def _same_root(first: str, second: str) -> bool:
    """Однокоренные слова по грубой основе: совпадение или вложенность."""
    first_root, second_root = _root(first), _root(second)
    if first_root == second_root:
        return True
    shorter, longer = sorted((first_root, second_root), key=len)
    return len(shorter) >= 5 and longer.startswith(shorter)


def _root(word: str) -> str:
    for ending in ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 2:
            return word[: -len(ending)]
    return word


def _last_word(words: list[str]) -> str:
    return words[-1] if words else ""


def _first_word(words: list[str]) -> str:
    return words[0] if words else ""


def _numbers(values: list[int]) -> str:
    if len(values) == 2:
        return f"{values[0]} и {values[1]}"
    return ", ".join(str(value) for value in values)


def _quoted(values: list[str]) -> str:
    return " и ".join(f"«{value}»" for value in values)


def _issue(code: str, lines: list[int], detail: str) -> dict[str, Any]:
    return {"code": code, "lines": lines, "detail": detail}
