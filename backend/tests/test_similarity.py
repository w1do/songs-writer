from app.services.similarity import find_copied_lines, find_copied_rhyme_pairs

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


def test_four_word_line_copy_is_found():
    fragments = ["Город тихо засыпает снова"]
    generated = "Город тихо засыпает снова"

    assert find_copied_lines(generated, fragments) == [generated]


def test_copied_rhyme_pair_is_found():
    fragments = [
        "[Куплет 1]\n"
        "я считаю этажи и провода\n"
        "и бегу по лужам в никуда"
    ]
    generated = (
        "мы меняем этажи на провода\n"
        "и летим по улицам в никуда"
    )

    assert find_copied_rhyme_pairs(generated, fragments) == generated.splitlines()


def test_rhyme_pair_needs_adjacent_lines():
    fragments = [
        "я считаю этажи и провода\n"
        "между нами сотни километров\n"
        "и бегу по лужам в никуда"
    ]
    generated = (
        "мы меняем этажи на провода\n"
        "и летим по улицам в никуда"
    )

    assert find_copied_rhyme_pairs(generated, fragments) == []


def test_rhyme_pair_ignores_different_endings():
    fragments = [
        "я считаю этажи и провода\n"
        "и бегу по лужам в никуда"
    ]

    assert find_copied_rhyme_pairs("мы меняем этажи на дома\nи летим в города", fragments) == []
