"""Разбиение текста референса на чанки для индексации.

Рэп-текст несёт смысл на уровне строк: переносы строк важны для рифмы,
поэтому строки не склеиваются, а чанки режутся по границам строк и блоков
(куплетов и припевов, разделённых пустой строкой).
"""

import re

LINE_BREAK_RE = re.compile(r"\r\n?")
SPACE_RE = re.compile(r"[ \t\u00a0]+")


def chunk_text(text: str, max_chars: int = 700, overlap_lines: int = 1) -> list[str]:
    """Разбить текст на чанки не длиннее max_chars с перекрытием строк.

    Текст делится по пустым строкам (куплеты и припевы). Блок длиннее лимита
    режется по строкам группами до max_chars; overlap_lines последних строк
    каждой группы повторяются в начале следующей. Пустой текст даёт [].
    """
    if not text or not text.strip():
        return []
    max_chars = max(1, max_chars)
    overlap_lines = max(0, overlap_lines)
    lines = _normalize_lines(text)
    if not lines:
        return []
    chunks: list[str] = []
    for block in _split_blocks(lines):
        block_text = "\n".join(block)
        if len(block_text) <= max_chars:
            chunks.append(block_text)
        else:
            chunks.extend(_split_long_block(block, max_chars, overlap_lines))
    return chunks


def _normalize_lines(text: str) -> list[str]:
    """Нормализовать переводы строк и пробелы, сохранив строки и пустые строки."""
    lines = LINE_BREAK_RE.sub("\n", text).split("\n")
    normalized = [SPACE_RE.sub(" ", line).strip() for line in lines]
    while normalized and not normalized[0]:
        normalized.pop(0)
    while normalized and not normalized[-1]:
        normalized.pop()
    return normalized


def _split_blocks(lines: list[str]) -> list[list[str]]:
    """Разбить строки на блоки по пустым строкам."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line:
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def _split_long_block(
    lines: list[str], max_chars: int, overlap_lines: int
) -> list[str]:
    """Разбить длинный блок по строкам с перекрытием."""
    chunks: list[str] = []
    total = len(lines)
    start = 0
    while start < total:
        group: list[str] = []
        length = 0
        index = start
        while index < total:
            added = len(lines[index]) + (1 if group else 0)
            if group and length + added > max_chars:
                break
            group.append(lines[index])
            length += added
            index += 1
        chunks.append("\n".join(group))
        if index >= total:
            break
        step = max(1, len(group) - min(overlap_lines, len(group) - 1))
        start += step
    return chunks
