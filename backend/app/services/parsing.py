"""Разбор загруженных файлов референсов в plain text."""

import io
import re
from pathlib import Path

import docx
from pypdf import PdfReader
from striprtf.striprtf import rtf_to_text

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
SUPPORTED_EXTENSIONS = frozenset({"txt", "md", "docx", "pdf", "rtf"})


class ReferenceParseError(Exception):
    """Ошибка разбора файла: код для API и понятное сообщение по-русски."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def file_extension(filename: str) -> str:
    """Расширение без точки в нижнем регистре; пустое, если его нет."""
    return Path(filename).suffix.lstrip(".").lower()


def extract_text(filename: str, content: bytes) -> str:
    """Разобрать файл в plain text или бросить ReferenceParseError."""
    extension = file_extension(filename)
    if extension not in SUPPORTED_EXTENSIONS:
        raise ReferenceParseError(
            "unsupported_format",
            "Формат файла не поддерживается. Можно загрузить txt, md, docx, pdf, rtf.",
        )
    if len(content) > MAX_FILE_BYTES:
        raise ReferenceParseError("too_large", "Файл больше 5 МБ.")
    if not content.strip():
        raise ReferenceParseError("empty_file", "Файл пустой.")
    try:
        if extension in {"txt", "md"}:
            text = _decode_text(content)
        elif extension == "docx":
            text = _docx_text(content)
        elif extension == "pdf":
            text = _pdf_text(content)
        else:
            text = _rtf_text(content)
    except ReferenceParseError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ReferenceParseError(
            "parse_error", "Не удалось прочитать файл: проверьте, что он не повреждён."
        ) from exc
    text = _normalize_text(text)
    if not text:
        raise ReferenceParseError("empty_file", "В файле нет текста.")
    if len(text) > MAX_TEXT_CHARS:
        raise ReferenceParseError(
            "too_large", "Текст длиннее 200 000 символов — сократите его."
        )
    return text


def _decode_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ReferenceParseError(
        "parse_error", "Не удалось определить кодировку файла. Сохраните его в UTF-8."
    )


def _docx_text(content: bytes) -> str:
    document = docx.Document(io.BytesIO(content))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def _pdf_text(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted:
        raise ReferenceParseError(
            "parse_error", "PDF защищён паролем — сохраните копию без пароля."
        )
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _rtf_text(content: bytes) -> str:
    return rtf_to_text(_decode_text(content), errors="ignore")


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
