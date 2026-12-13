import json
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import ai, auth
from app.ai import router as ai_router
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import ReferenceText, Rule
from app.references import router as references_router
from app.rules import router as rules_router
from app.songs import router as songs_router
from app.services.quality import (
    analyze_lines,
    build_quality_retry_note,
    parse_banned_terms,
)
from app.services.reference_context import (
    build_banned_terms_block,
    build_rules_block,
    limit_banned_terms,
)

REFERENCE_TEXT = "ночной город и мокрый асфальт под фонарями"
CLEAN_VARIANTS = {"variants": ["фонари считают шаги до рассвета"]}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "admin_email", "admin@example.com")
    monkeypatch.setattr(settings, "admin_password", "correct-password")
    monkeypatch.setattr(settings, "session_secret", "test-secret")

    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE songs ADD COLUMN IF NOT EXISTS story TEXT")
        )
        connection.execute(
            text(
                "ALTER TABLE songs ADD COLUMN IF NOT EXISTS kind VARCHAR(20) "
                "NOT NULL DEFAULT 'draft'"
            )
        )
        connection.execute(
            text(
                "ALTER TABLE songs ADD COLUMN IF NOT EXISTS analysis_status VARCHAR(20)"
            )
        )
        connection.execute(
            text(
                "ALTER TABLE songs ADD COLUMN IF NOT EXISTS reference_folder_id "
                "INTEGER REFERENCES reference_folders(id) ON DELETE SET NULL"
            )
        )
        connection.execute(
            text(
                "ALTER TABLE reference_texts "
                "ADD COLUMN IF NOT EXISTS style_profile JSONB"
            )
        )
        connection.execute(
            text(
                "TRUNCATE songs, messages, presets, reference_folders, "
                "reference_texts, rules CASCADE"
            )
        )

    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(songs_router)
    app.include_router(references_router)
    app.include_router(rules_router)
    app.include_router(ai_router)
    test_client = TestClient(app)
    response = test_client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    assert response.status_code == 200
    return test_client


def create_song(client):
    folder = client.post(
        "/reference-folders", json={"name": f"RAP {uuid.uuid4().hex[:8]}"}
    )
    assert folder.status_code == 201
    folder_id = folder.json()["id"]
    with SessionLocal() as db:
        db.add(
            ReferenceText(
                folder_id=folder_id, title="RAP reference", text=REFERENCE_TEXT
            )
        )
        db.commit()
    response = client.post(
        "/songs",
        json={"idea": "rainy city at night", "reference_folder_id": folder_id},
    )
    assert response.status_code == 201
    return response.json()


def add_rule(category, title, value, is_active=True):
    with SessionLocal() as db:
        rule = Rule(category=category, title=title, text=value, is_active=is_active)
        db.add(rule)
        db.commit()
        return rule.id


def captured_completion(monkeypatch, contents):
    calls = []
    replies = list(contents)

    def _call(system_prompt, user_prompt, transport=None):
        calls.append({"system": system_prompt, "user": user_prompt})
        return replies[min(len(calls) - 1, len(replies) - 1)]

    monkeypatch.setattr(ai, "request_completion", _call)
    return calls


def test_parse_banned_terms_splits_by_separators():
    terms = parse_banned_terms("душа, судьба; навеки\nв никуда")

    assert terms == ["душа", "судьба", "навеки", "в никуда"]


def test_parse_banned_terms_normalizes_case_and_yo_and_drops_duplicates():
    terms = parse_banned_terms("Душа, ДУША; ёлка\n\n  Ёлка  ,,")

    assert terms == ["душа", "елка"]


def test_parse_banned_terms_keeps_multiword_expressions():
    assert parse_banned_terms("на самом деле ; в никуда") == [
        "на самом деле",
        "в никуда",
    ]


def test_parse_banned_terms_returns_empty_for_blank_text():
    assert parse_banned_terms("   \n , ; ") == []


def test_banned_word_matches_cases_and_plural():
    text = "[VERSE]\nя помню эти дороги днём\nи ночью шёл по дорогам"

    issues = analyze_lines(text, banned_terms=["дорога"])

    assert [issue["code"] for issue in issues] == ["banned_word", "banned_word"]
    assert issues[0]["lines"] == [1]
    assert issues[1]["lines"] == [2]
    assert "«дорога»" in issues[0]["detail"]
    assert "перепиши строку без него" in issues[0]["detail"]


def test_banned_word_matches_yo_and_case():
    issues = analyze_lines("Ёлки горят в окне", banned_terms=["елка"])

    assert [issue["code"] for issue in issues] == ["banned_word"]


def test_banned_word_expression_matches_consecutive_words():
    matched = analyze_lines("мы уходим в никуда", banned_terms=["в никуда"])

    assert [issue["code"] for issue in matched] == ["banned_word"]
    assert analyze_lines("никуда в сторону", banned_terms=["в никуда"]) == []


def test_banned_word_short_term_matches_only_exact_word():
    assert analyze_lines("тяжёлый рокот вдали", banned_terms=["рок"]) == []
    issues = analyze_lines("это рок", banned_terms=["рок"])

    assert [issue["code"] for issue in issues] == ["banned_word"]


def test_banned_word_matches_inflected_forms():
    text = "душа не спит\nи души ждут\nпод душой холодной"

    issues = analyze_lines(text, banned_terms=["душа"])

    assert [issue["lines"] for issue in issues] == [[1], [2], [3]]


def test_banned_word_does_not_match_same_stem_prefix():
    assert analyze_lines("в комнате душно", banned_terms=["душа"]) == []
    assert analyze_lines("не нужно душить себя", banned_terms=["душа"]) == []
    assert analyze_lines("большой город, тихая больница", banned_terms=["боль"]) == []
    assert analyze_lines("на столе остыл обед", banned_terms=["стой"]) == []
    assert analyze_lines("мрачный дом у дороги", banned_terms=["мрак"]) == []


def test_banned_word_matches_cases_of_bol():
    text = "от боли не сплю\nболей не счесть\nживу с болью"

    issues = analyze_lines(text, banned_terms=["боль"])

    assert [issue["lines"] for issue in issues] == [[1], [2], [3]]


def test_banned_word_matches_sudba_forms_but_not_sudya():
    text = "судьбой своей горжусь\nсудьбе не верю\nя выбрал эту судьбу"

    issues = analyze_lines(text, banned_terms=["судьба"])

    assert [issue["lines"] for issue in issues] == [[1], [2], [3]]
    assert analyze_lines("судья сегодня строг", banned_terms=["судьба"]) == []


def test_banned_word_matches_mrak_forms():
    issues = analyze_lines("нет мрака в окнах\nи тень идёт мраком", banned_terms=["мрак"])

    assert [issue["lines"] for issue in issues] == [[1], [2]]


def test_banned_word_four_letter_term_keeps_stem():
    issues = analyze_lines("не стой в дверях", banned_terms=["стой"])

    assert [issue["code"] for issue in issues] == ["banned_word"]
    assert analyze_lines("пустой стол стоит у окна", banned_terms=["стой"]) == []


def test_banned_word_does_not_match_partial_prefix():
    assert analyze_lines("я строю дома", banned_terms=["дом"]) == []
    assert analyze_lines("Garage sale in town", banned_terms=["rage"]) == []


def test_banned_word_multiword_term_inflects_each_token():
    assert [issue["code"] for issue in analyze_lines(
        "чёрной души не боюсь", banned_terms=["черная душа"]
    )] == ["banned_word"]
    assert analyze_lines("в комнате темно", banned_terms=["в никуда"]) == []


def test_banned_word_english_matches_word_start():
    issues = analyze_lines("я ненавижу this hated town", banned_terms=["hate"])

    assert [issue["code"] for issue in issues] == ["banned_word"]


def test_banned_word_issues_go_first_in_retry_note():
    text = "[VERSE]\nпустая ночная дорога\nшаги считают эти дороги\nи мрак"

    issues = analyze_lines(text, banned_terms=["мрак"])
    note = build_quality_retry_note(issues)

    assert issues[0]["code"] == "banned_word"
    assert "запрещённое слово" in note
    assert "в строке 3 использовано «мрак»" in note


def test_banned_block_lists_terms():
    block = build_banned_terms_block(["душа", "в никуда"])

    assert block is not None
    assert block.startswith("Запрещённые слова и выражения.")
    assert "в других падежах" in block
    assert block.endswith("душа, в никуда")


def test_no_banned_terms_no_block():
    assert build_banned_terms_block([]) is None


def test_banned_block_is_cut_at_whole_terms():
    terms = [f"термин{index}" for index in range(400)]

    block = build_banned_terms_block(terms)

    assert block is not None
    listed = block.split(":", 1)[1].strip().split(", ")
    assert len(listed) <= 300
    assert len(block) <= 3000
    assert listed == terms[: len(listed)]


def test_banned_block_and_check_share_one_limited_list():
    terms = [f"слово{index:04d}" for index in range(400)]

    kept = limit_banned_terms(terms)
    block = build_banned_terms_block(terms)

    assert block is not None
    assert len(kept) < len(terms)
    assert block.split(":", 1)[1].strip().split(", ") == kept


def test_banned_terms_beyond_prompt_limit_do_not_trigger_retry(
    client, monkeypatch
):
    song = create_song(client)
    terms = [f"слово{index:04d}" for index in range(400)]
    listed = ", ".join(terms)
    add_rule("banned_words", "Длинный список", listed)
    kept = limit_banned_terms(parse_banned_terms(listed))
    dropped = [term for term in terms if term not in kept]
    calls = captured_completion(
        monkeypatch, [json.dumps({"variants": [dropped[0]]})]
    )

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 1
    assert "quality_warnings" not in response.json()
    assert dropped[0] not in calls[0]["system"]
    assert kept[0] in calls[0]["system"]


def test_rules_block_with_only_banned_rules_is_empty():
    class BannedRule:
        category = "banned_words"
        title = "Список"
        text = "душа, мрак"
        position = 0
        id = 1

    assert build_rules_block([BannedRule()]) is None


def test_rules_block_skips_banned_words_category():
    class SampleRule:
        def __init__(self, category, title, value, position=0, rule_id=1):
            self.category = category
            self.title = title
            self.text = value
            self.position = position
            self.id = rule_id

    rules = [
        SampleRule("banned_words", "Список", "душа, мрак"),
        SampleRule("style", "Живой язык", "Пиши разговорно.", position=1, rule_id=2),
    ]

    block = build_rules_block(rules)

    assert block is not None
    assert "### Стиль" in block
    assert "душа" not in block
    assert "жёсткий список" not in block


def test_rules_api_accepts_banned_words_category(client):
    created = client.post(
        "/rules",
        json={"category": "banned_words", "title": "Мой список", "text": "душа, мрак"},
    )

    assert created.status_code == 201
    assert created.json()["category"] == "banned_words"
    labels = {
        item["key"]: item["label"] for item in client.get("/rules/categories").json()
    }
    assert labels["banned_words"] == "Запрещённые слова (жёсткий список)"


def test_banned_rule_goes_to_hard_block_after_references(client, monkeypatch):
    song = create_song(client)
    add_rule("style", "Живой язык", "Пиши разговорно.")
    add_rule("banned_words", "Мой список", "мрак, душа")
    calls = captured_completion(monkeypatch, [json.dumps(CLEAN_VARIANTS)])

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    system_prompt = calls[0]["system"]
    assert "Запрещённые слова и выражения" in system_prompt
    assert "### Запрещённые слова (жёсткий список)" not in system_prompt
    assert "в других падежах, числах, временах" in system_prompt
    assert system_prompt.rstrip().endswith("мрак, душа")
    assert system_prompt.index("Образцы — целые тексты") < system_prompt.index(
        "Запрещённые слова и выражения"
    )


def test_banned_word_triggers_retry_with_instruction(client, monkeypatch):
    song = create_song(client)
    add_rule("banned_words", "Мой список", "мрак")
    banned = {"variants": ["в окне один мрак"], "note": None}
    calls = captured_completion(
        monkeypatch, [json.dumps(banned), json.dumps(CLEAN_VARIANTS)]
    )

    response = client.post(
        f"/songs/{song['id']}/line-action", json={"action": "rewrite", "line": "в окне"}
    )

    assert response.status_code == 200
    assert len(calls) == 2
    assert "запрещённое слово" in calls[1]["user"]
    assert "в строке 1 использовано «мрак»" in calls[1]["user"]
    assert "Исправляемый вариант (строки пронумерованы):" in calls[1]["user"]
    assert calls[1]["user"].rstrip().endswith("1. в окне один мрак")
    assert "quality_warnings" not in response.json()


def test_banned_word_left_after_retry_returns_quality_warning(client, monkeypatch):
    song = create_song(client)
    add_rule("banned_words", "Мой список", "мрак")
    banned = {"variants": ["в окне один мрак"], "note": None}
    calls = captured_completion(monkeypatch, [json.dumps(banned), json.dumps(banned)])

    response = client.post(
        f"/songs/{song['id']}/continue-section",
        json={"section": "[VERSE]\nфонари и асфальт"},
    )

    assert response.status_code == 200
    assert len(calls) == 2
    warnings = response.json()["quality_warnings"]
    assert [warning["code"] for warning in warnings] == ["banned_word"]
    assert "«мрак»" in warnings[0]["detail"]


def test_inactive_banned_rule_is_ignored(client, monkeypatch):
    song = create_song(client)
    add_rule("banned_words", "Мой список", "мрак", is_active=False)
    calls = captured_completion(monkeypatch, [json.dumps(CLEAN_VARIANTS)])

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 1
    assert "Запрещённые слова и выражения" not in calls[0]["system"]


def test_chat_banned_word_triggers_retry_and_warning(client, monkeypatch):
    song = create_song(client)
    add_rule("banned_words", "Мой список", "мрак")
    reply = {"reply": "готово", "lyrics": "[VERSE]\nв окне один мрак"}
    calls = captured_completion(monkeypatch, [json.dumps(reply), json.dumps(reply)])

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "продолжи"})

    assert response.status_code == 200
    assert len(calls) == 2
    assert "запрещённое слово" in calls[1]["user"]
    assert [warning["code"] for warning in response.json()["quality_warnings"]] == [
        "banned_word"
    ]
