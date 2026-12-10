from app.services.similarity import find_copied_lines

FRAGMENTS = [
    "[Куплет 1]\n"
    "Я иду по улице и вижу как горит закат\n"
    "Мысли в голове несутся вразнобой\n"
    "Город засыпает, но я не сплю опять",
    "[Припев]\n"
    "Это мой город, это мой ритм\n"
    "Я дышу им каждый новый день",
]


def test_exact_copied_line_is_found():
    generated = (
        "[Куплет 2]\n"
        "Меня не догоняет этот шумный мир\n"
        "Я иду по улице и вижу как горит закат"
    )

    copied = find_copied_lines(generated, FRAGMENTS)

    assert copied == ["Я иду по улице и вижу как горит закат"]


def test_copy_with_minor_edits_is_found():
    generated = "Я иду по улице и вижу как ярко горит закат"

    copied = find_copied_lines(generated, FRAGMENTS)

    assert copied == [generated]


def test_markers_case_and_yo_are_ignored():
    generated = "[ПРИПЕВ] это мой город это мой ритм"

    copied = find_copied_lines(generated, FRAGMENTS)

    assert copied == [generated]


def test_short_slogans_are_not_treated_as_copy():
    generated = "Я иду вперёд\nЭто мой город"

    assert find_copied_lines(generated, FRAGMENTS) == []


def test_different_lines_are_not_copied():
    generated = (
        "Космический корабль летит сквозь тёмную пустоту\n"
        "На орбите тихо, только звёзды шепчут мне"
    )

    assert find_copied_lines(generated, FRAGMENTS) == []


def test_empty_inputs_return_empty():
    assert find_copied_lines("", FRAGMENTS) == []
    assert find_copied_lines("любая строка текста здесь", []) == []


def test_duplicates_are_reported_once():
    line = "Я иду по улице и вижу как горит закат"

    copied = find_copied_lines(f"{line}\n{line}", FRAGMENTS)

    assert copied == [line]


def test_short_reference_lines_do_not_match_long_generated_lines():
    fragments = ["это мой город"]
    generated = "Это мой город, но другой, и я здесь чужой совсем"

    assert find_copied_lines(generated, fragments) == []
