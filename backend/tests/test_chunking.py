from app.services.chunking import chunk_text

VERSE = "[Куплет 1]\nЯ иду по улице, вижу как горит закат\nМысли в голове несутся вразнобой\nГород засыпает, но я не сплю опять"

CHORUS = "[Припев]\nЭто мой город, это мой ритм\nЯ дышу им каждый день"


def test_chunk_text_splits_blocks_by_blank_lines():
    text = f"{VERSE}\n\n{CHORUS}"

    chunks = chunk_text(text)

    assert len(chunks) == 2
    assert chunks[0].startswith("[Куплет 1]")
    assert chunks[1].startswith("[Припев]")


def test_chunk_text_keeps_line_breaks_and_markers():
    chunks = chunk_text(VERSE)

    assert len(chunks) == 1
    assert chunks[0].splitlines() == VERSE.splitlines()


def test_chunk_text_normalizes_line_endings_and_spaces():
    text = "Первая строка   с   лишними пробелами\r\nВторая строка\tс табом\r\n\r\n\r\n"

    chunks = chunk_text(text)

    assert chunks == ["Первая строка с лишними пробелами\nВторая строка с табом"]


def test_chunk_text_splits_long_verse_with_overlap():
    lines = [f"Строка номер {index} про город и дорогу" for index in range(20)]
    text = "\n".join(lines)

    chunks = chunk_text(text, max_chars=120, overlap_lines=1)

    assert len(chunks) > 2
    assert all(len(chunk) <= 120 for chunk in chunks)
    for previous, current in zip(chunks, chunks[1:]):
        assert previous.splitlines()[-1] == current.splitlines()[0]
    joined = [line for chunk in chunks for line in chunk.splitlines()]
    assert set(lines) <= set(joined)


def test_chunk_text_returns_empty_for_blank_text():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  \t ") == []


def test_chunk_text_keeps_single_too_long_line():
    long_line = "а" * 50

    chunks = chunk_text(long_line, max_chars=10)

    assert chunks == [long_line]
