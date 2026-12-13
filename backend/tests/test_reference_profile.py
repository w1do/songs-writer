import uuid

import pytest
from sqlalchemy import text

from app.database import Base, SessionLocal, engine
from app.models import ReferenceFolder, ReferenceText
from app.services import reference_profile
from app.services.reference_profile import build_profile, profile_summary

AABB_TEXT = """[Куплет 1]
Я иду к тебе домой
Словно город стал стеной
За спиной гудят дороги
И сбиваются с тревоги"""

ABAB_TEXT = """[Куплет 2]
Я иду к тебе домой
За спиной гудят дороги
Словно город стал стеной
И сбиваются с тревоги"""

ABBA_TEXT = """[Куплет 3]
Я иду к тебе домой
За спиной гудят дороги
И сбиваются с тревоги
Словно город стал стеной"""

ABCB_TEXT = """[Куплет 4]
Я иду к тебе домой
За спиной гудят дороги
Ночь роняет капли с неба
И сбиваются с тревоги"""

FREE_TEXT = """[Куплет 5]
Я включаю микрофон в четыре утра
За окном молчит пустая улица
Пальцы помнят эти струны до конца
И никто не просит оставаться"""

INTERNAL_RHYME_TEXT = """[Припев]
Я привыкаю, тайно таю, но держусь"""


def test_sections_skip_service_lines_and_split_by_blank_lines():
    text = """[Intro]
Строка интро
[Куплет 1]
Первая строка
Вторая строка

[Припев: MACAN & A.V.G]
Третья строка"""

    profile = build_profile(text)

    assert profile["version"] == 1
    assert profile["sections"] == 3
    assert profile["lines"] == 4
    assert profile["avg_lines_per_section"] == 1.3


def test_only_service_lines_give_empty_profile():
    profile = build_profile("[Припев]\n[Куплет 2: A.V.G]")

    assert profile["sections"] == 0
    assert profile["lines"] == 0
    assert profile["rhyme"]["dominant_scheme"] == "free"
    assert profile["rhyme"]["examples"] == []
    assert profile["lexicon"]["top_words"] == []
    assert profile["summary"] == ""


def test_empty_text_is_safe():
    profile = build_profile("")

    assert profile["version"] == 1
    assert profile["syllables"] == {"mean": 0, "min": 0, "max": 0}
    assert profile["rhyme"]["rhymed_line_share"] == 0.0
    assert profile["rhyme"]["multi_syllable_share"] == 0.0
    assert profile["rhyme"]["internal_rhyme_share"] == 0.0
    assert profile["summary"] == ""
    assert profile_summary(profile) == ""


def test_profile_summary_handles_missing_profile():
    assert profile_summary(None) == ""
    assert profile_summary({}) == ""


def test_scheme_aabb():
    profile = build_profile(AABB_TEXT)

    assert profile["rhyme"]["dominant_scheme"] == "AABB"
    assert profile["rhyme"]["schemes"] == {"AABB": 1}
    assert profile["rhyme"]["rhymed_line_share"] == 1.0


def test_scheme_abab():
    profile = build_profile(ABAB_TEXT)

    assert profile["rhyme"]["dominant_scheme"] == "ABAB"
    assert profile["rhyme"]["schemes"] == {"ABAB": 1}
    assert profile["rhyme"]["rhymed_line_share"] == 1.0


def test_scheme_abba():
    profile = build_profile(ABBA_TEXT)

    assert profile["rhyme"]["dominant_scheme"] == "ABBA"
    assert profile["rhyme"]["schemes"] == {"ABBA": 1}


def test_scheme_abcb_and_free_sections_counted_separately():
    profile = build_profile(f"{ABCB_TEXT}\n\n{FREE_TEXT}")

    assert profile["sections"] == 2
    assert profile["rhyme"]["schemes"] == {"ABCB": 1, "free": 1}
    assert profile["rhyme"]["dominant_scheme"] == "ABCB"
    assert profile["rhyme"]["rhymed_line_share"] == 0.25


def test_no_rhymes_give_free_scheme():
    profile = build_profile(FREE_TEXT)

    assert profile["rhyme"]["dominant_scheme"] == "free"
    assert profile["rhyme"]["schemes"] == {"free": 1}
    assert profile["rhyme"]["rhymed_line_share"] == 0.0
    assert profile["rhyme"]["examples"] == []


def test_multi_syllable_share_counts_compound_rhymes():
    profile = build_profile(ABAB_TEXT)

    # «домой» — «стеной» односложная рифма, «дороги» — «тревоги» многосложная.
    assert profile["rhyme"]["multi_syllable_share"] == 0.5


def test_internal_rhyme_inside_line_is_counted():
    profile = build_profile(INTERNAL_RHYME_TEXT)

    assert profile["rhyme"]["internal_rhyme_share"] == 1.0
    assert ["привыкаю", "таю"] in profile["rhyme"]["examples"]


def test_examples_are_real_pairs_without_repeats():
    text = f"{AABB_TEXT}\n\n{ABAB_TEXT}\n\n{ABBA_TEXT}"

    profile = build_profile(text)
    examples = profile["rhyme"]["examples"]
    words = [word for pair in examples for word in pair]

    assert examples
    assert len(examples) <= 8
    assert all(len(pair) == 2 for pair in examples)
    assert len(words) == len(set(words))
    assert ["дороги", "тревоги"] in examples


def test_syllables_counted_per_vowel():
    profile = build_profile("Ночь роняет капли с неба")

    assert profile["syllables"] == {"mean": 8, "min": 8, "max": 8}


def test_lexicon_lists_frequent_meaningful_words():
    text = """[Припев]
Ночь зовёт меня в дорогу
Ночь не спрашивает много
Я иду в свою дорогу
И не жду от ночи много"""

    profile = build_profile(text)

    assert profile["lexicon"]["top_words"][:2] == ["ночь", "дорогу"]
    assert 0 < profile["lexicon"]["unique_ratio"] < 1


def test_summary_is_short_russian_sentences():
    text = f"{AABB_TEXT}\n\n{ABAB_TEXT}\n\n{FREE_TEXT}"
    profile = build_profile(text)
    summary = profile["summary"]

    assert profile_summary(profile) == summary
    assert summary.startswith("Секций: 3")
    assert "рифма" in summary
    assert "Примеры рифм:" in summary
    assert len(summary) <= reference_profile.MAX_SUMMARY_CHARS


def test_long_summary_is_truncated_to_limit():
    lines = [f"Строка номер {number} про дорогу и тревогу" for number in range(200)]

    profile = build_profile("\n".join(lines))

    assert profile["summary"]
    assert len(profile["summary"]) <= reference_profile.MAX_SUMMARY_CHARS


@pytest.fixture
def db():
    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "ALTER TABLE reference_texts "
                "ADD COLUMN IF NOT EXISTS style_profile JSONB"
            )
        )
        connection.execute(
            text("TRUNCATE reference_folders, reference_texts CASCADE")
        )
    with SessionLocal() as session:
        yield session


def make_reference(db, value):
    folder = ReferenceFolder(name=f"RAP {uuid.uuid4().hex[:8]}")
    db.add(folder)
    db.commit()
    reference = ReferenceText(folder_id=folder.id, title="Синтетика", text=value)
    db.add(reference)
    db.commit()
    return reference


def test_ensure_profile_builds_and_stores_missing_profile(db):
    reference = make_reference(db, AABB_TEXT)
    assert reference.style_profile is None

    profile = reference_profile.ensure_profile(db, reference)

    assert profile["rhyme"]["dominant_scheme"] == "AABB"
    assert reference.style_profile == profile
    with SessionLocal() as other_session:
        stored = other_session.get(ReferenceText, reference.id)
        assert stored.style_profile == profile


def test_ensure_profile_keeps_existing_profile(db):
    stored_profile = {"version": 1, "summary": "Профиль уже посчитан"}
    reference = make_reference(db, AABB_TEXT)
    reference.style_profile = stored_profile
    db.commit()

    profile = reference_profile.ensure_profile(db, reference)

    assert profile == stored_profile


def test_ensure_profile_returns_none_for_empty_text(db):
    reference = make_reference(db, "   ")

    assert reference_profile.ensure_profile(db, reference) is None
    assert reference.style_profile is None
