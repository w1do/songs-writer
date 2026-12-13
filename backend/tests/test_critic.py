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
from app.models import ReferenceText
from app.references import router as references_router
from app.services import critic
from app.services.ai import AIServiceError
from app.services.critic import (
    MAX_ISSUE_CHARS,
    MAX_ISSUES,
    build_critic_retry_note,
    critique_text,
    parse_critique,
)
from app.songs import router as songs_router

REFERENCE_TEXT = "ночной город и мокрый асфальт под фонарями"
CLEAN_LINE = "фонари считают шаги до рассвета"
CLEAN_VARIANTS = {"variants": [CLEAN_LINE]}
CLEAN_REPLY = {"reply": "готово", "lyrics": f"[VERSE]\n{CLEAN_LINE}"}
CRITIC_ISSUE = "строка 1: рифма случайная — подбери другую концевую пару"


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


def captured_completion(monkeypatch, contents):
    calls = []
    replies = list(contents)

    def _call(system_prompt, user_prompt, transport=None):
        calls.append({"system": system_prompt, "user": user_prompt})
        return replies[min(len(calls) - 1, len(replies) - 1)]

    monkeypatch.setattr(ai, "request_completion", _call)
    return calls


def captured_critic(monkeypatch, contents):
    """Подменить модель критика: его ответы приходят отдельно от генерации."""
    calls = []
    replies = list(contents)

    def _call(system_prompt, user_prompt, transport=None, **options):
        calls.append({"system": system_prompt, "user": user_prompt, **options})
        return replies[min(len(calls) - 1, len(replies) - 1)]

    monkeypatch.setattr(critic, "request_completion", _call)
    return calls


def critique_json(*issues):
    return json.dumps({"issues": list(issues)}, ensure_ascii=False)


def test_parse_critique_reads_plain_json():
    content = critique_json(
        {"line": 2, "problem": "натянутая рифма", "fix": "смени концевую пару"}
    )

    assert parse_critique(content) == [
        "строка 2: натянутая рифма — смени концевую пару"
    ]


def test_parse_critique_reads_fenced_json():
    issues = critique_json({"problem": "канцелярит", "fix": "проще"})
    content = f"```json\n{issues}\n```"

    assert parse_critique(content) == ["канцелярит — проще"]


def test_parse_critique_returns_empty_for_garbage():
    assert parse_critique("не JSON вовсе") == []
    assert parse_critique("") == []
    assert parse_critique(json.dumps({"issues": "нет"})) == []


def test_parse_critique_skips_malformed_issues():
    content = json.dumps(
        {
            "issues": [
                {"problem": "", "fix": ""},
                5,
                {"problem": None},
                {"problem": "повтор мысли", "fix": "убери вторую строку"},
            ]
        },
        ensure_ascii=False,
    )

    assert parse_critique(content) == ["повтор мысли — убери вторую строку"]


def test_parse_critique_limits_issues_and_length():
    issues = [
        {"line": index + 1, "problem": "проблема " + "а" * 300, "fix": "фикс"}
        for index in range(9)
    ]

    notes = parse_critique(critique_json(*issues))

    assert len(notes) == MAX_ISSUES
    assert all(len(note) <= MAX_ISSUE_CHARS for note in notes)
    assert notes[0].endswith("…")


def test_parse_critique_empty_list_means_no_issues():
    assert parse_critique(critique_json()) == []


def test_critique_text_sends_text_terms_and_profiles(monkeypatch):
    calls = captured_critic(monkeypatch, [critique_json()])

    critique_text(
        CLEAN_LINE,
        rhyme_profile_summaries=["Преобладает парная рифма AABB."],
        banned_terms=["мрак"],
        request_note="продолжи куплет",
    )

    payload = json.loads(calls[0]["user"])
    assert payload["text"] == CLEAN_LINE
    assert payload["banned_terms"] == ["мрак"]
    assert payload["rhyme_profiles"] == ["Преобладает парная рифма AABB."]
    assert payload["request"] == "продолжи куплет"
    assert calls[0]["temperature"] == 0.2
    assert calls[0]["model"] == settings.ai_model
    assert calls[0]["timeout_seconds"] == settings.ai_critic_timeout


def test_critique_text_uses_configured_model(monkeypatch):
    monkeypatch.setattr(settings, "ai_critic_model", "critic-model")
    calls = captured_critic(monkeypatch, [critique_json()])

    critique_text(CLEAN_LINE)

    assert calls[0]["model"] == "critic-model"


def test_critique_text_returns_empty_on_blank_text():
    assert critique_text("   ") == []


def test_critique_text_returns_empty_on_provider_error(monkeypatch):
    def failing(system_prompt, user_prompt, transport=None, **options):
        raise AIServiceError("AI provider is not configured")

    monkeypatch.setattr(critic, "request_completion", failing)

    assert critique_text(CLEAN_LINE) == []


def test_critic_provider_error_does_not_break_generation(client, monkeypatch):
    song = create_song(client)
    calls = captured_completion(monkeypatch, [json.dumps(CLEAN_VARIANTS)])

    def failing(system_prompt, user_prompt, transport=None, **options):
        raise AIServiceError("AI provider timed out")

    monkeypatch.setattr(critic, "request_completion", failing)

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert response.json()["variants"] == [CLEAN_LINE]
    assert len(calls) == 1


def test_critic_non_json_response_does_not_break_generation(client, monkeypatch):
    song = create_song(client)
    calls = captured_completion(monkeypatch, [json.dumps(CLEAN_VARIANTS)])
    critic_calls = captured_critic(monkeypatch, ["совсем не JSON"])

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 1
    assert len(critic_calls) == 1


def test_critic_issues_trigger_single_retry_with_their_text(client, monkeypatch):
    song = create_song(client)
    calls = captured_completion(
        monkeypatch, [json.dumps(CLEAN_VARIANTS), json.dumps(CLEAN_VARIANTS)]
    )
    critic_calls = captured_critic(
        monkeypatch,
        [critique_json({"line": 1, "problem": "рифма случайная", "fix": "смени пару"})],
    )

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 2
    assert len(critic_calls) == 1
    assert "строка 1: рифма случайная — смени пару" in calls[1]["user"]
    assert "не теряя смысла" in calls[1]["user"]
    assert "Исправляемый вариант (строки пронумерованы):" in calls[1]["user"]
    assert calls[1]["user"].rstrip().endswith(f"1. {CLEAN_LINE}")
    assert "quality_warnings" not in response.json()


def test_retry_prompt_numbers_lines_like_the_detector(client, monkeypatch):
    song = create_song(client)
    first = "[VERSE]\nночь в окне\n\nночь в дверях"
    calls = captured_completion(
        monkeypatch, [json.dumps({"variants": [first]}), json.dumps(CLEAN_VARIANTS)]
    )
    captured_critic(
        monkeypatch,
        [critique_json({"line": 2, "problem": "рифма слабая", "fix": "смени пару"})],
    )

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 2
    retry = calls[1]["user"]
    assert "строка 2" in retry
    assert "Исправляемый вариант (строки пронумерованы):" in retry
    assert "1. ночь в окне" in retry
    assert "2. ночь в дверях" in retry
    assert "[VERSE]" not in retry.split("Исправляемый вариант", 1)[1]


def test_retry_prompt_marks_multiple_variants(client, monkeypatch):
    song = create_song(client)
    first = {"variants": [["первый вариант строки", "вторая строка"], ["третий"]]}
    calls = captured_completion(
        monkeypatch, [json.dumps(first), json.dumps(CLEAN_VARIANTS)]
    )
    captured_critic(monkeypatch, [critique_json({"problem": "повтор мысли"})])

    response = client.post(f"/songs/{song['id']}/create-chorus")

    assert response.status_code == 200
    assert len(calls) == 2
    retry = calls[1]["user"]
    assert "Исправляемый вариант (строки пронумерованы):" in retry
    assert "вариантов было несколько" in retry
    assert "1. первый вариант строки" in retry
    assert "2. вторая строка" in retry
    assert "3. третий" in retry


def test_retry_prompt_cuts_numbered_text_by_whole_lines(client, monkeypatch):
    song = create_song(client)
    long_line = "и снова слово " * 200
    calls = captured_completion(
        monkeypatch,
        [json.dumps({"variants": [f"{CLEAN_LINE}\n{long_line}"]}), json.dumps(CLEAN_VARIANTS)],
    )
    captured_critic(monkeypatch, [critique_json({"problem": "повтор мысли"})])

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 2
    block = calls[1]["user"].split(
        "Исправляемый вариант (строки пронумерованы):", 1
    )[1]
    assert f"1. {CLEAN_LINE}" in block
    assert long_line.strip() not in block
    assert len(block) < 2000


def test_critic_issues_join_quality_retry_note(client, monkeypatch):
    song = create_song(client)
    broken = {"variants": ["ночь в окне\nночь в дверях\nночь в каждом шаге"]}
    calls = captured_completion(
        monkeypatch, [json.dumps(broken), json.dumps(CLEAN_VARIANTS)]
    )
    captured_critic(monkeypatch, [critique_json({"problem": "повтор мысли"})])

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 2
    assert "недочёты по тексту" in calls[1]["user"]
    assert "повтор мысли" in calls[1]["user"]


def test_critic_receives_reference_rhyme_profiles(client, monkeypatch):
    song = create_song(client)
    captured_completion(monkeypatch, [json.dumps(CLEAN_VARIANTS)])
    critic_calls = captured_critic(monkeypatch, [critique_json()])

    client.post(f"/songs/{song['id']}/create-hook")

    payload = json.loads(critic_calls[0]["user"])
    assert payload["rhyme_profiles"][0].startswith("Секций:")


def test_critic_without_issues_makes_one_generation_call(client, monkeypatch):
    song = create_song(client)
    calls = captured_completion(monkeypatch, [json.dumps(CLEAN_VARIANTS)])
    captured_critic(monkeypatch, [critique_json()])

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 1


def test_disabled_critic_is_not_called(client, monkeypatch):
    monkeypatch.setattr(settings, "ai_critic_enabled", False)
    song = create_song(client)
    calls = captured_completion(monkeypatch, [json.dumps(CLEAN_VARIANTS)])
    critic_calls = captured_critic(monkeypatch, [critique_json({"problem": "слабо"})])

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert len(calls) == 1
    assert critic_calls == []


@pytest.mark.parametrize(
    "path", ["structure-suggestion", "prepare-track", "finish-song"]
)
def test_textless_actions_do_not_call_critic(client, monkeypatch, path):
    song = create_song(client)
    replies = {
        "structure-suggestion": {"sections": ["VERSE", "CHORUS"], "reason": None},
        "finish-song": {"comments": ["припев сильнее куплета"]},
        "prepare-track": {
            "style_prompt": "melancholic rap",
            "negative_style_prompt": None,
            "performance": None,
            "generation_settings": {},
        },
    }
    captured_completion(monkeypatch, [json.dumps(replies[path])])
    critic_calls = captured_critic(monkeypatch, [critique_json({"problem": "слабо"})])

    response = client.post(f"/songs/{song['id']}/{path}")

    assert response.status_code == 200
    assert critic_calls == []


def test_chat_does_not_call_critic(client, monkeypatch):
    song = create_song(client)
    calls = captured_completion(monkeypatch, [json.dumps(CLEAN_REPLY)])
    critic_calls = captured_critic(monkeypatch, [critique_json({"problem": "слабо"})])

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "продолжи"})

    assert response.status_code == 200
    assert len(calls) == 1
    assert critic_calls == []


def test_critic_retry_note_lists_notes():
    note = build_critic_retry_note([CRITIC_ISSUE])

    assert note.startswith("Замечания к предыдущему варианту")
    assert f"- {CRITIC_ISSUE}" in note
