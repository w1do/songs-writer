from app.services.quality import analyze_lines, build_quality_retry_note

CLEAN_TEXT = (
    "[VERSE]\n"
    "фонари считают шаги до рассвета\n"
    "пустой троллейбус уходит в депо\n"
    "\n"
    "[CHORUS]\n"
    "я ещё здесь, я ещё дышу\n"
    "этот город помнит меня"
)


def codes(issues):
    return [issue["code"] for issue in issues]


def test_clean_text_has_no_issues():
    assert analyze_lines(CLEAN_TEXT) == []


def test_self_rhyme_detects_same_root_line_endings():
    text = "[VERSE]\nпустая ночная дорога\nшаги считают эти дороги"

    issues = analyze_lines(text)

    assert codes(issues) == ["self_rhyme"]
    assert issues[0]["lines"] == [1, 2]
    assert "дорога" in issues[0]["detail"]
    assert "дороги" in issues[0]["detail"]


def test_repeated_last_word_detects_word_at_end_of_two_lines():
    text = (
        "[VERSE]\n"
        "я снова смотрю в эту ночь\n"
        "город молчит и уходит прочь\n"
        "оставляю всё это в ночь"
    )

    issues = analyze_lines(text)

    assert codes(issues) == ["repeated_last_word"]
    assert issues[0]["lines"] == [1, 3]
    assert "ночь" in issues[0]["detail"]


def test_repeated_line_detects_verbatim_repeat_in_verse():
    text = (
        "[VERSE]\n"
        "город спит под серым снегом\n"
        "я иду по мокрым лужам\n"
        "город спит под серым снегом"
    )

    issues = analyze_lines(text)

    assert "repeated_line" in codes(issues)
    repeated = next(issue for issue in issues if issue["code"] == "repeated_line")
    assert repeated["lines"] == [1, 3]
    assert "город спит под серым снегом" in repeated["detail"]


def test_chorus_repeats_are_not_reported():
    text = (
        "[CHORUS]\n"
        "держи меня за руку\n"
        "сердце стучит в такт\n"
        "\n"
        "[CHORUS]\n"
        "держи меня за руку\n"
        "сердце стучит в такт"
    )

    assert analyze_lines(text) == []


def test_same_line_start_detects_two_consecutive_lines():
    text = (
        "[VERSE]\n"
        "я вижу свет в конце тоннеля\n"
        "я слышу шум в пустом вагоне\n"
        "поезд уходит в ночь"
    )

    issues = analyze_lines(text)

    assert codes(issues) == ["same_line_start"]
    assert issues[0]["lines"] == [1, 2]
    assert "я" in issues[0]["detail"]


def test_same_line_start_detects_three_lines_in_block():
    text = (
        "[VERSE]\n"
        "я открываю дверь\n"
        "поезд стоит в депо\n"
        "я смотрю в окно\n"
        "никто не вышел\n"
        "я остаюсь один"
    )

    issues = analyze_lines(text)

    assert codes(issues) == ["same_line_start"]
    assert issues[0]["lines"] == [1, 3, 5]


def test_tautology_detects_three_repeats_in_block():
    text = (
        "[VERSE]\n"
        "ночь пришла в наш тихий двор\n"
        "тишина, и снова ночь внутри\n"
        "смотри, уже ночь за окном"
    )

    issues = analyze_lines(text)

    assert codes(issues) == ["tautology"]
    assert issues[0]["lines"] == [1, 2, 3]
    assert "ночь" in issues[0]["detail"]


def test_variants_are_checked_independently():
    assert analyze_lines(["я иду домой", "я иду домой"]) == []


def test_retry_note_lists_issue_labels():
    issues = analyze_lines("[VERSE]\nпустая ночная дорога\nшаги считают эти дороги")

    note = build_quality_retry_note(issues)

    assert "недочёты по тексту" in note
    assert "саморифма" in note
    assert "дорога" in note


AABB_CLEAN = (
    "[VERSE]\n"
    "я помню этот тихий двор и ночь\n"
    "ты уходила, я не смог помочь\n"
    "в окне горел холодный свет\n"
    "и никого со мной нет"
)

AABB_BROKEN = (
    "[VERSE]\n"
    "я помню этот тихий двор и ночь\n"
    "ты уходила, я не смог помочь\n"
    "в окне горел холодный свет\n"
    "а на стене висела тишина"
)

SHORT_LINES = "[VERSE]\nя иду домой\nгород спит давно"


def test_rhyme_scheme_matches_when_lines_follow_scheme():
    assert analyze_lines(AABB_CLEAN, rhyme_scheme="AABB") == []


def test_rhyme_scheme_mismatch_detects_lines_outside_group_rhyme():
    issues = analyze_lines(AABB_BROKEN, rhyme_scheme="AABB")

    assert codes(issues) == ["rhyme_scheme_mismatch"]
    assert issues[0]["lines"] == [3, 4]
    assert "схема AABB" in issues[0]["detail"]
    assert "свет" in issues[0]["detail"]
    assert "тишина" in issues[0]["detail"]


def test_rhyme_scheme_abab_checks_cross_rhymes():
    text = (
        "[VERSE]\n"
        "на стене висит портрет\n"
        "я не помню этот день\n"
        "и в окне погасший свет\n"
        "на плече лежит лишь тень"
    )

    assert analyze_lines(text, rhyme_scheme="ABAB") == []
    assert codes(analyze_lines(text, rhyme_scheme="AABB")) == [
        "rhyme_scheme_mismatch",
        "rhyme_scheme_mismatch",
    ]


def test_rhyme_scheme_free_and_unset_do_not_check():
    assert analyze_lines(SHORT_LINES) == []
    assert analyze_lines(SHORT_LINES, rhyme_scheme="free") == []


def test_rhyme_scheme_mismatch_works_without_other_settings():
    issues = analyze_lines(SHORT_LINES, rhyme_scheme="AABB")

    assert codes(issues) == ["rhyme_scheme_mismatch"]
    assert issues[0]["lines"] == [1, 2]


def test_syllable_out_of_range_detects_short_and_long_lines():
    issues = analyze_lines(SHORT_LINES, syllables_range=(10, 12))

    assert codes(issues) == ["syllable_out_of_range", "syllable_out_of_range"]
    assert [issue["lines"] for issue in issues] == [[1], [2]]
    assert "в строке 1 слогов: 5" in issues[0]["detail"]
    assert "допустимо от 10 до 12" in issues[0]["detail"]


def test_syllable_range_matches_when_lines_fit():
    assert analyze_lines(SHORT_LINES, syllables_range=(5, 6)) == []


def test_syllable_range_counts_vowels_per_line():
    text = "[VERSE]\nночь пришла\nгород спит под снегом"

    issues = analyze_lines(text, syllables_range=(4, 5))

    assert [issue["lines"] for issue in issues] == [[1], [2]]
    assert "слогов: 3" in issues[0]["detail"]
    assert "слогов: 6" in issues[1]["detail"]


def test_retry_note_lists_scheme_and_syllable_labels():
    issues = analyze_lines(
        SHORT_LINES, rhyme_scheme="AABB", syllables_range=(10, 12)
    )

    note = build_quality_retry_note(issues)

    assert "не та схема рифмовки" in note
    assert "слоги вне диапазона" in note
