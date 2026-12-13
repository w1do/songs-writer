import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import ai, auth
from app.ai import router as ai_router
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import Message, ReferenceText
from app.references import router as references_router
from app.services import reference_index
from app.services.ai import PRESET_CONTEXT_FIELDS, AIServiceError
from app.services.reference_index import ReferenceChunk
from app.songs import router as songs_router

VALID_ANALYSIS = {
    "theme": "rainy city night",
    "emotion": "melancholy",
    "genre": "rap",
    "bpm": 92,
    "energy": 0.4,
    "structure": ["VERSE", "CHORUS", "VERSE", "CHORUS"],
}

REFERENCE_FRAGMENT = ReferenceChunk(
    reference_id=1,
    folder_id=1,
    title="RAP reference",
    chunk_index=0,
    text="ночной город и мокрый асфальт под фонарями",
    score=0.9,
)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "admin_email", "admin@example.com")
    monkeypatch.setattr(settings, "admin_password", "correct-password")
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    # Поиск находит фрагмент: ответы не содержат уведомление об отсутствии фрагментов.
    monkeypatch.setattr(
        reference_index, "search", lambda *args, **kwargs: [REFERENCE_FRAGMENT]
    )

    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE songs ADD COLUMN IF NOT EXISTS story TEXT"))
        connection.execute(
            text(
                "ALTER TABLE songs ADD COLUMN IF NOT EXISTS kind VARCHAR(20) NOT NULL DEFAULT 'draft'"
            )
        )
        connection.execute(
            text("ALTER TABLE songs ADD COLUMN IF NOT EXISTS analysis_status VARCHAR(20)")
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
                "reference_texts CASCADE"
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


def create_song(client, **overrides):
    folder = client.post(
        "/reference-folders", json={"name": f"RAP {uuid.uuid4().hex[:8]}"}
    )
    assert folder.status_code == 201
    folder_id = folder.json()["id"]
    with SessionLocal() as db:
        db.add(
            ReferenceText(
                folder_id=folder_id,
                title="RAP reference",
                text="ночной город и мокрый асфальт под фонарями",
            )
        )
        db.commit()
    response = client.post(
        "/songs",
        json={
            "idea": "rainy city at night",
            "reference_folder_id": folder_id,
            **overrides,
        },
    )
    assert response.status_code == 201
    return response.json()


def fake_completion(content):
    def _call(system_prompt, user_prompt, transport=None):
        return content

    return _call


def test_analyze_idea_saves_valid_analysis_and_logs_messages(client, monkeypatch):
    song = create_song(client)
    completion = fake_completion(json.dumps(VALID_ANALYSIS))
    monkeypatch.setattr(ai, "request_completion", completion)

    response = client.post(f"/songs/{song['id']}/analyze-idea")

    assert response.status_code == 200
    assert response.json()["analysis"] == VALID_ANALYSIS
    assert response.json()["lyrics"] is None


def test_analyze_idea_keeps_song_intact_on_invalid_ai_response(client, monkeypatch):
    song = create_song(client)
    client.patch(f"/songs/{song['id']}", json={"lyrics": "[VERSE]\nkeep me"})
    invalid = {**VALID_ANALYSIS, "bpm": 500}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(invalid)))

    response = client.post(f"/songs/{song['id']}/analyze-idea")

    assert response.status_code == 502
    after = client.get(f"/songs/{song['id']}").json()
    assert after["analysis"] is None
    assert after["lyrics"] == "[VERSE]\nkeep me"


def test_analyze_idea_rejects_non_json_response(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion("not json"))

    response = client.post(f"/songs/{song['id']}/analyze-idea")

    assert response.status_code == 502
    assert client.get(f"/songs/{song['id']}").json()["analysis"] is None


def test_analyze_idea_provider_error_returns_502_and_logs_error(client, monkeypatch):
    song = create_song(client)

    def failing(system_prompt, user_prompt, transport=None):
        raise AIServiceError("AI provider timed out")

    monkeypatch.setattr(ai, "request_completion", failing)

    response = client.post(f"/songs/{song['id']}/analyze-idea")

    assert response.status_code == 502
    assert response.json()["detail"] == "AI provider timed out"
    from app.database import SessionLocal

    with SessionLocal() as db:
        messages = db.query(Message).filter(Message.song_id == uuid.UUID(song["id"]))
        roles = [m.role for m in messages.all()]
    assert "error" in roles


def test_analyze_idea_logs_request_and_response_on_success(client, monkeypatch):
    song = create_song(client)
    completion = fake_completion(json.dumps(VALID_ANALYSIS))
    monkeypatch.setattr(ai, "request_completion", completion)

    client.post(f"/songs/{song['id']}/analyze-idea")

    from app.database import SessionLocal

    with SessionLocal() as db:
        messages = db.query(Message).filter(Message.song_id == uuid.UUID(song["id"]))
        roles = [m.role for m in messages.all()]
    assert roles == ["user", "assistant"]


def test_analyze_idea_missing_song_returns_404(client):
    response = client.post(f"/songs/{uuid.uuid4()}/analyze-idea")

    assert response.status_code == 404


def test_analyze_idea_without_session_returns_401(client):
    song = create_song(client)
    client.cookies.clear()

    response = client.post(f"/songs/{song['id']}/analyze-idea")

    assert response.status_code == 401


LINE_ACTION_RESULT = {"variants": ["first variant", "second variant"], "note": None}


@pytest.mark.parametrize(
    "action", ["variants", "continue", "rewrite", "rhyme", "flow", "vocal"]
)
def test_line_action_returns_variants_for_each_action(client, monkeypatch, action):
    song = create_song(client)
    lyrics = "[VERSE]\nrain on the glass"
    client.patch(f"/songs/{song['id']}", json={"lyrics": lyrics})
    completion = fake_completion(json.dumps(LINE_ACTION_RESULT))
    monkeypatch.setattr(ai, "request_completion", completion)

    response = client.post(
        f"/songs/{song['id']}/line-action",
        json={"action": action, "line": "rain on the glass"},
    )

    assert response.status_code == 200
    assert response.json() == LINE_ACTION_RESULT
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] == lyrics


def test_continue_section_returns_variants_without_changing_lyrics(client, monkeypatch):
    song = create_song(client)
    lyrics = "[VERSE]\nrain on the glass"
    client.patch(f"/songs/{song['id']}", json={"lyrics": lyrics})
    result = {"variants": ["cold wind in the street\nlights go out"], "note": None}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(result)))

    response = client.post(
        f"/songs/{song['id']}/continue-section", json={"section": lyrics}
    )

    assert response.status_code == 200
    assert response.json() == result
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] == lyrics


def test_continue_section_rejects_empty_section(client):
    song = create_song(client)

    response = client.post(
        f"/songs/{song['id']}/continue-section", json={"section": ""}
    )

    assert response.status_code == 422


def test_line_action_rejects_selection_outside_line(client):
    song = create_song(client)

    response = client.post(
        f"/songs/{song['id']}/line-action",
        json={"action": "rewrite", "line": "rain on the glass", "selection": "snow"},
    )

    assert response.status_code == 422


def test_line_action_rejects_unknown_action(client):
    song = create_song(client)

    response = client.post(
        f"/songs/{song['id']}/line-action", json={"action": "delete", "line": "rain"}
    )

    assert response.status_code == 422


def test_line_action_invalid_ai_response_returns_502(client, monkeypatch):
    song = create_song(client)
    empty = fake_completion(json.dumps({"variants": []}))
    monkeypatch.setattr(ai, "request_completion", empty)

    response = client.post(
        f"/songs/{song['id']}/line-action",
        json={"action": "variants", "line": "rain"},
    )

    assert response.status_code == 502


def test_create_hook_returns_variants(client, monkeypatch):
    song = create_song(client)
    hooks = {"variants": ["hook one", "hook two"]}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(hooks)))

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    assert response.json() == {"variants": ["hook one", "hook two"]}


def test_create_chorus_returns_multiple_variants(client, monkeypatch):
    song = create_song(client)
    chorus = {"variants": [["line a", "line b"], ["line c", "line d"]]}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(chorus)))

    response = client.post(f"/songs/{song['id']}/create-chorus")

    assert response.status_code == 200
    assert response.json() == chorus


def test_create_hook_provider_error_returns_502_and_logs_error(client, monkeypatch):
    song = create_song(client)

    def failing(system_prompt, user_prompt, transport=None):
        raise AIServiceError("AI provider timed out")

    monkeypatch.setattr(ai, "request_completion", failing)

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 502
    from app.database import SessionLocal

    with SessionLocal() as db:
        messages = db.query(Message).filter(Message.song_id == uuid.UUID(song["id"]))
        roles = [m.role for m in messages.all()]
    assert roles == ["user", "error"]


def test_structure_suggestion_returns_sections(client, monkeypatch):
    song = create_song(client)
    result = {
        "sections": ["VERSE", "CHORUS", "VERSE", "CHORUS"],
        "reason": "classic form",
    }
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(result)))

    response = client.post(f"/songs/{song['id']}/structure-suggestion")

    assert response.status_code == 200
    assert response.json() == result


def test_finish_song_returns_comments_and_keeps_lyrics(client, monkeypatch):
    song = create_song(client)
    lyrics = "[VERSE]\nkeep the original text"
    client.patch(f"/songs/{song['id']}", json={"lyrics": lyrics})
    comments = {"comments": ["tighten the bridge"]}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(comments)))

    response = client.post(f"/songs/{song['id']}/finish-song")

    assert response.status_code == 200
    assert response.json() == {"comments": ["tighten the bridge"]}
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] == lyrics


def test_prepare_track_saves_all_fields_and_keeps_lyrics(client, monkeypatch):
    song = create_song(client)
    lyrics = "[VERSE]\nkeep the original text"
    client.patch(f"/songs/{song['id']}", json={"lyrics": lyrics})
    prepared = {
        "style_prompt": "melancholic rap, soft piano",
        "negative_style_prompt": "heavy distortion",
        "performance": "low, slow delivery",
        "generation_settings": {"bpm": 92, "duration": 180},
    }
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(prepared)))

    response = client.post(f"/songs/{song['id']}/prepare-track")

    assert response.status_code == 200
    body = response.json()
    assert body["track_settings"] == {
        "style_prompt": "melancholic rap, soft piano",
        "negative_style_prompt": "heavy distortion",
        "performance": "low, slow delivery",
    }
    assert body["generation_settings"] == {"bpm": 92, "duration": 180}
    assert body["lyrics"] == lyrics


def test_prepare_track_invalid_response_keeps_song_intact(client, monkeypatch):
    song = create_song(client)
    invalid = {"style_prompt": ""}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(invalid)))

    response = client.post(f"/songs/{song['id']}/prepare-track")

    assert response.status_code == 502
    after = client.get(f"/songs/{song['id']}").json()
    assert after["track_settings"] is None
    assert after["generation_settings"] is None


def test_ai_action_missing_song_returns_404(client):
    response = client.post(f"/songs/{uuid.uuid4()}/create-hook")

    assert response.status_code == 404


def test_draft_lyrics_uses_analysis_and_keeps_lyrics(client, monkeypatch):
    song = create_song(client)
    lyrics = "[VERSE]\nkeep the original text"
    client.patch(f"/songs/{song['id']}", json={"lyrics": lyrics})
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    result = {"variants": ["[VERSE]\nrain on the glass\n\n[CHORUS]\nhold on"]}
    captured = {}

    def capturing(system_prompt, user_prompt, transport=None):
        captured["user_prompt"] = user_prompt
        return json.dumps(result)

    monkeypatch.setattr(ai, "request_completion", capturing)

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 200
    assert response.json() == result
    assert "melancholy" in captured["user_prompt"]
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] == lyrics


def test_draft_lyrics_requires_analysis(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(
        ai, "request_completion", fake_completion(json.dumps({"variants": ["x"]}))
    )

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 409


def test_draft_lyrics_rejects_invalid_ai_response(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    monkeypatch.setattr(
        ai, "request_completion", fake_completion(json.dumps({"variants": []}))
    )

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 502


def test_draft_lyrics_accepts_json_wrapped_in_text(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    content = 'Вот вариант:\n{"variants": ["[VERSE]\\nrain on the glass"]}'
    monkeypatch.setattr(ai, "request_completion", fake_completion(content))

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 200
    assert response.json() == {"variants": ["[VERSE]\nrain on the glass"]}


def test_draft_lyrics_keeps_at_most_three_variants(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    content = json.dumps({"variants": ["a", "b", "c", "d"]})
    monkeypatch.setattr(ai, "request_completion", fake_completion(content))

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 200
    assert response.json() == {"variants": ["a", "b", "c"]}


def test_draft_lyrics_accepts_raw_newlines_inside_json_strings(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    content = '{"variants": ["[VERSE]\nrain on the glass\n\n[CHORUS]\nhold on"]}'
    monkeypatch.setattr(ai, "request_completion", fake_completion(content))

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 200
    assert response.json() == {"variants": ["[VERSE]\nrain on the glass\n\n[CHORUS]\nhold on"]}


def test_draft_lyrics_ignores_extra_fields_and_line_lists(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    content = json.dumps(
        {"variants": [["[VERSE]", "rain on the glass"]], "note": "ok"}
    )
    monkeypatch.setattr(ai, "request_completion", fake_completion(content))

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 200
    assert response.json() == {"variants": ["[VERSE]\nrain on the glass"]}


def test_draft_lyrics_error_log_keeps_raw_response(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    monkeypatch.setattr(ai, "request_completion", fake_completion("не JSON вообще"))

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 502
    from app.database import SessionLocal

    with SessionLocal() as db:
        errors = (
            db.query(Message)
            .filter(Message.song_id == uuid.UUID(song["id"]), Message.role == "error")
            .all()
        )
    assert any(
        (m.message_metadata or {}).get("raw_response") == "не JSON вообще" for m in errors
    )


REFERENCE_ANALYSIS = {
    "theme": "night drive",
    "emotions": ["calm", "longing"],
    "genre_context": ["synthwave"],
    "bpm": 100,
    "energy": "medium",
    "structure": ["VERSE", "CHORUS"],
    "delivery": "singing",
    "rhyme_and_flow": "long chained rhymes",
    "transcript": "neon lights on the highway",
}
DRAFT_RESULT = {"variants": ["[VERSE]\nrain on the glass"]}


def create_reference_preset(**fields):
    from app.database import SessionLocal
    from app.models import Preset

    with SessionLocal() as db:
        preset = Preset(**{"name": "reference preset", "genre": "synthwave", **fields})
        db.add(preset)
        db.commit()
        return str(preset.id)


def create_analyzed_song(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS)))
    client.post(f"/songs/{song['id']}/analyze-idea")
    return song


def capture_completion(monkeypatch, content):
    calls = []

    def _call(system_prompt, user_prompt, transport=None):
        calls.append(user_prompt)
        return content

    monkeypatch.setattr(ai, "request_completion", _call)
    return calls


def test_draft_lyrics_adds_preset_as_style_context(client, monkeypatch):
    song = create_analyzed_song(client, monkeypatch)
    preset_id = create_reference_preset(
        genre="synthwave", bpm_min=96, bpm_max=104, style_prompt="warm synth vocal"
    )
    calls = capture_completion(monkeypatch, json.dumps(DRAFT_RESULT))

    response = client.post(
        f"/songs/{song['id']}/draft-lyrics", json={"preset_id": preset_id}
    )

    assert response.status_code == 200
    assert response.json() == DRAFT_RESULT
    prompt = json.loads(calls[0])
    style = prompt["style_context"]
    assert style["guidance"]
    assert style["genre"] == "synthwave"
    assert style["bpm_min"] == 96
    assert style["bpm_max"] == 104
    assert style["style_prompt"] == "warm synth vocal"
    assert "negative_style_prompt" not in style
    assert prompt["song"]["analysis"]["emotion"] == "melancholy"


def test_draft_lyrics_without_preset_id_has_no_style_context(client, monkeypatch):
    song = create_analyzed_song(client, monkeypatch)
    calls = capture_completion(monkeypatch, json.dumps(DRAFT_RESULT))

    assert client.post(f"/songs/{song['id']}/draft-lyrics").status_code == 200
    assert client.post(
        f"/songs/{song['id']}/draft-lyrics", json={}
    ).status_code == 200

    without_body = json.loads(calls[0])
    assert without_body == json.loads(calls[1])
    assert set(without_body) == {"song", "request"}
    assert without_body["request"] == {}


def test_draft_lyrics_unknown_preset_returns_404(client, monkeypatch):
    song = create_analyzed_song(client, monkeypatch)
    calls = capture_completion(monkeypatch, json.dumps(DRAFT_RESULT))

    response = client.post(
        f"/songs/{song['id']}/draft-lyrics", json={"preset_id": str(uuid.uuid4())}
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Preset not found"
    assert calls == []


def test_draft_lyrics_uses_preset_of_reference_song(client, monkeypatch):
    from app.database import SessionLocal
    from app.models import Song

    song = create_analyzed_song(client, monkeypatch)
    preset_id = create_reference_preset(genre="ballad")
    with SessionLocal() as db:
        reference = Song(title="reference.mp3", kind="reference", preset_id=uuid.UUID(preset_id))
        db.add(reference)
        db.commit()
    calls = capture_completion(monkeypatch, json.dumps(DRAFT_RESULT))

    response = client.post(
        f"/songs/{song['id']}/draft-lyrics", json={"preset_id": preset_id}
    )

    assert response.status_code == 200
    assert json.loads(calls[0])["style_context"]["genre"] == "ballad"


def test_draft_lyrics_reference_transcript_stays_out_of_message_journal(
    client, monkeypatch
):
    from app.database import SessionLocal
    from app.models import Song

    song = create_analyzed_song(client, monkeypatch)
    preset_id = create_reference_preset(genre="synthwave", style_prompt="warm synth vocal")
    with SessionLocal() as db:
        reference = Song(
            title="reference.mp3",
            kind="reference",
            analysis_status="done",
            analysis=REFERENCE_ANALYSIS,
            preset_id=uuid.UUID(preset_id),
        )
        db.add(reference)
        db.commit()
    capture_completion(monkeypatch, json.dumps(DRAFT_RESULT))

    response = client.post(
        f"/songs/{song['id']}/draft-lyrics", json={"preset_id": preset_id}
    )

    assert response.status_code == 200
    transcript = REFERENCE_ANALYSIS["transcript"]
    with SessionLocal() as db:
        messages = (
            db.query(Message).filter(Message.song_id == uuid.UUID(song["id"])).all()
        )
    assert messages
    for message in messages:
        assert transcript not in message.content
        assert transcript not in json.dumps(message.message_metadata or {})
    style_logs = [
        m.message_metadata["style_context"]
        for m in messages
        if "style_context" in (m.message_metadata or {})
    ]
    assert len(style_logs) == 1
    assert set(style_logs[0]) <= {"guidance", *PRESET_CONTEXT_FIELDS}


def test_draft_lyrics_rejects_malformed_preset_id(client, monkeypatch):
    song = create_analyzed_song(client, monkeypatch)
    calls = capture_completion(monkeypatch, json.dumps(DRAFT_RESULT))

    response = client.post(
        f"/songs/{song['id']}/draft-lyrics", json={"preset_id": "not-a-uuid"}
    )

    assert response.status_code == 422
    assert calls == []


def test_chat_saves_messages_and_updates_lyrics(client, monkeypatch):
    song = create_song(client)
    reply = {"reply": "Усилил припев", "lyrics": "[CHORUS]\nновый припев"}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(reply)))

    response = client.post(
        f"/songs/{song['id']}/chat", json={"message": "  усиль припев  "}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "Усилил припев"
    assert body["lyrics"] == "[CHORUS]\nновый припев"
    assert [m["role"] for m in body["messages"]] == ["user", "assistant"]
    assert body["messages"][0]["content"] == "усиль припев"
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] == (
        "[CHORUS]\nновый припев"
    )


def test_chat_without_lyrics_change_keeps_lyrics(client, monkeypatch):
    song = create_song(client)
    client.patch(f"/songs/{song['id']}", json={"lyrics": "[VERSE]\nkeep"})
    reply = {"reply": "Какой бридж нужен?", "lyrics": None}
    monkeypatch.setattr(ai, "request_completion", fake_completion(json.dumps(reply)))

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "хочу"})

    assert response.status_code == 200
    assert response.json()["lyrics"] == "[VERSE]\nkeep"
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] == "[VERSE]\nkeep"


def test_chat_prompt_contains_story_preset_and_history(client, monkeypatch):
    from app.database import SessionLocal
    from app.models import Preset

    with SessionLocal() as db:
        preset = Preset(name="Trap", genre="trap", bpm_min=140)
        db.add(preset)
        db.commit()
        preset_id = str(preset.id)
    song = create_song(client, preset_id=preset_id)
    client.patch(
        f"/songs/{song['id']}",
        json={"story": "история про ночной город", "lyrics": "[VERSE]\nold"},
    )
    captured = {}

    def capturing(system_prompt, user_prompt, transport=None):
        captured["user"] = user_prompt
        return json.dumps({"reply": "ок", "lyrics": None})

    monkeypatch.setattr(ai, "request_completion", capturing)

    client.post(f"/songs/{song['id']}/chat", json={"message": "первый"})
    client.post(f"/songs/{song['id']}/chat", json={"message": "второй"})

    prompt = json.loads(captured["user"])
    assert prompt["song"]["story"] == "история про ночной город"
    assert prompt["song"]["lyrics"] == "[VERSE]\nold"
    assert prompt["song"]["preset"]["genre"] == "trap"
    assert prompt["song"]["messages"][-1] == {"role": "assistant", "content": "ок"}
    assert prompt["song"]["messages"][0] == {"role": "user", "content": "первый"}
    assert prompt["message"] == "второй"


ALL_SONG_SETTINGS = {
    "story": "история про ночной город",
    "lyrics": "[VERSE]\nраньше написанный текст",
    "analysis": {
        "theme": "одиночество",
        "emotion": "меланхолия",
        "genre": "trap",
        "bpm": 140,
        "energy": 0.6,
        "structure": ["[VERSE]", "[CHORUS]"],
    },
    "track_settings": {
        "style_prompt": "тёплый синт из песни",
        "performance": "[DOUBLE] на припев",
        "mix_notes": "широкий реверб",
    },
    "generation_settings": {"duration": 180, "seed": 42},
}


def capture_song_context(monkeypatch, content):
    captured = {}

    def capturing(system_prompt, user_prompt, transport=None):
        captured["user"] = user_prompt
        return content

    monkeypatch.setattr(ai, "request_completion", capturing)
    return captured


def create_full_preset():
    return create_reference_preset(
        name="Night trap",
        genre="trap",
        bpm_min=130,
        bpm_max=150,
        energy=0.8,
        style_prompt="тёплый синт",
        negative_style_prompt="без крика",
        sound_scene="ночная улица после дождя",
        hooks_prompt="короткий хук",
        effects_prompt="эхо на припев",
        chorus_vocal_style="двойной вокал",
        description="мрачный трап про город",
    )


FULL_PRESET_CONTEXT = {
    "name": "Night trap",
    "genre": "trap",
    "bpm_min": 130,
    "bpm_max": 150,
    "energy": 0.8,
    "style_prompt": "тёплый синт",
    "negative_style_prompt": "без крика",
    "sound_scene": "ночная улица после дождя",
    "hooks_prompt": "короткий хук",
    "effects_prompt": "эхо на припев",
    "chorus_vocal_style": "двойной вокал",
    "description": "мрачный трап про город",
}


def test_chat_prompt_contains_all_song_settings(client, monkeypatch):
    song = create_song(client, preset_id=create_full_preset())
    patched = client.patch(f"/songs/{song['id']}", json=ALL_SONG_SETTINGS)
    assert patched.status_code == 200
    captured = capture_song_context(
        monkeypatch, json.dumps({"reply": "ок", "lyrics": None})
    )

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "что дальше"})

    assert response.status_code == 200
    song_context = json.loads(captured["user"])["song"]
    assert song_context["story"] == ALL_SONG_SETTINGS["story"]
    assert song_context["lyrics"] == ALL_SONG_SETTINGS["lyrics"]
    assert song_context["analysis"] == ALL_SONG_SETTINGS["analysis"]
    assert song_context["track_settings"] == ALL_SONG_SETTINGS["track_settings"]
    assert (
        song_context["generation_settings"] == ALL_SONG_SETTINGS["generation_settings"]
    )
    assert song_context["preset"] == FULL_PRESET_CONTEXT


def test_generation_prompt_contains_all_song_settings(client, monkeypatch):
    song = create_song(client, preset_id=create_full_preset())
    assert client.patch(f"/songs/{song['id']}", json=ALL_SONG_SETTINGS).status_code == 200
    captured = capture_song_context(monkeypatch, json.dumps({"variants": ["хук"]}))

    response = client.post(f"/songs/{song['id']}/create-hook")

    assert response.status_code == 200
    song_context = json.loads(captured["user"])["song"]
    assert song_context["story"] == ALL_SONG_SETTINGS["story"]
    assert song_context["analysis"] == ALL_SONG_SETTINGS["analysis"]
    assert song_context["track_settings"] == ALL_SONG_SETTINGS["track_settings"]
    assert (
        song_context["generation_settings"] == ALL_SONG_SETTINGS["generation_settings"]
    )
    assert song_context["preset"] == FULL_PRESET_CONTEXT
    assert "messages" not in song_context


def test_chat_history_skips_service_records_of_other_ai_actions(client, monkeypatch):
    song = create_song(client)
    with SessionLocal() as db:
        db.add_all(
            [
                Message(
                    song_id=uuid.UUID(song["id"]),
                    role="user",
                    content="analyze-idea",
                    message_metadata={"action": "analyze-idea"},
                ),
                Message(
                    song_id=uuid.UUID(song["id"]),
                    role="assistant",
                    content=json.dumps(VALID_ANALYSIS),
                    message_metadata={"action": "analyze-idea"},
                ),
                Message(
                    song_id=uuid.UUID(song["id"]),
                    role="error",
                    content="AI provider timed out",
                    message_metadata={"action": "analyze-idea"},
                ),
            ]
        )
        db.commit()
    captured = capture_song_context(
        monkeypatch, json.dumps({"reply": "ок", "lyrics": None})
    )

    client.post(f"/songs/{song['id']}/chat", json={"message": "первый"})
    client.post(f"/songs/{song['id']}/chat", json={"message": "второй"})

    messages = json.loads(captured["user"])["song"]["messages"]
    assert messages == [
        {"role": "user", "content": "первый"},
        {"role": "assistant", "content": "ок"},
    ]


CHAT_STARTED_AT = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def chat_message(song_id, role, content, action, offset_seconds):
    return Message(
        song_id=uuid.UUID(song_id),
        role=role,
        content=content,
        message_metadata={"action": action},
        created_at=CHAT_STARTED_AT + timedelta(seconds=offset_seconds),
    )


def test_list_messages_returns_only_chat_records(client):
    song = create_song(client)
    with SessionLocal() as db:
        db.add_all(
            [
                chat_message(song["id"], "assistant", "Усилил припев", "chat", 2),
                chat_message(song["id"], "user", "analyze-idea", "analyze-idea", 1),
                chat_message(
                    song["id"],
                    "assistant",
                    json.dumps(VALID_ANALYSIS),
                    "analyze-idea",
                    3,
                ),
                chat_message(song["id"], "user", "draft-lyrics", "draft-lyrics", 4),
                chat_message(song["id"], "error", "AI provider timed out", "chat", 5),
                chat_message(song["id"], "user", "усиль припев", "chat", 0),
            ]
        )
        db.commit()

    response = client.get(f"/songs/{song['id']}/messages")

    assert response.status_code == 200
    assert [(m["role"], m["content"]) for m in response.json()] == [
        ("user", "усиль припев"),
        ("assistant", "Усилил припев"),
    ]


def test_list_messages_skips_records_of_other_ai_actions(client, monkeypatch):
    song = create_song(client)
    monkeypatch.setattr(
        ai, "request_completion", fake_completion(json.dumps(VALID_ANALYSIS))
    )
    assert client.post(f"/songs/{song['id']}/analyze-idea").status_code == 200
    replies = iter(
        [
            json.dumps({"reply": "первый ответ", "lyrics": None}),
            json.dumps({"reply": "второй ответ", "lyrics": None}),
        ]
    )
    monkeypatch.setattr(
        ai, "request_completion", lambda s, u, transport=None: next(replies)
    )

    client.post(f"/songs/{song['id']}/chat", json={"message": "первый"})
    client.post(f"/songs/{song['id']}/chat", json={"message": "второй"})

    body = client.get(f"/songs/{song['id']}/messages").json()

    assert len(body) == 4
    assert {(m["role"], m["content"]) for m in body} == {
        ("user", "первый"),
        ("assistant", "первый ответ"),
        ("user", "второй"),
        ("assistant", "второй ответ"),
    }


def test_chat_missing_song_returns_404(client):
    response = client.post(f"/songs/{uuid.uuid4()}/chat", json={"message": "hi"})

    assert response.status_code == 404


def test_chat_blank_message_returns_422(client):
    song = create_song(client)

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "   "})

    assert response.status_code == 422
    assert client.get(f"/songs/{song['id']}").json() is not None


def test_chat_provider_error_saves_user_message_only(client, monkeypatch):
    song = create_song(client)

    def failing(system_prompt, user_prompt, transport=None):
        raise AIServiceError("AI provider timed out")

    monkeypatch.setattr(ai, "request_completion", failing)

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "hi"})

    assert response.status_code == 502
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] is None
    from app.database import SessionLocal

    with SessionLocal() as db:
        roles = [
            m.role
            for m in db.query(Message)
            .filter(Message.song_id == uuid.UUID(song["id"]))
            .order_by(Message.created_at)
            .all()
        ]
    assert roles == ["user", "error"]


def test_chat_retries_once_on_invalid_json(client, monkeypatch):
    song = create_song(client)
    valid = json.dumps({"reply": "готово", "lyrics": "[CHORUS]\nx"})
    responses = iter(["not json", valid])
    monkeypatch.setattr(ai, "request_completion", lambda s, u, transport=None: next(responses))

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "hi"})

    assert response.status_code == 200
    assert response.json()["reply"] == "готово"


def test_chat_invalid_json_twice_returns_502_and_keeps_lyrics(client, monkeypatch):
    song = create_song(client)
    client.patch(f"/songs/{song['id']}", json={"lyrics": "[VERSE]\nkeep"})
    monkeypatch.setattr(ai, "request_completion", fake_completion("not json"))

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "hi"})

    assert response.status_code == 502
    assert client.get(f"/songs/{song['id']}").json()["lyrics"] == "[VERSE]\nkeep"


TAUTOLOGY_VARIANT = (
    "ночь пришла в наш тихий двор\n"
    "тишина, и снова ночь внутри\n"
    "смотри, уже ночь за окном"
)


def test_quality_issues_trigger_retry_and_return_warnings(client, monkeypatch):
    song = create_song(client)
    result = {"variants": [TAUTOLOGY_VARIANT], "note": None}
    calls = capture_completion(monkeypatch, json.dumps(result))

    response = client.post(
        f"/songs/{song['id']}/continue-section",
        json={"section": "[VERSE]\nфонари и асфальт"},
    )

    assert response.status_code == 200
    assert len(calls) == 2
    assert "недочёты по тексту" in calls[1]
    body = response.json()
    assert [issue["code"] for issue in body["quality_warnings"]] == ["tautology"]
    assert body["quality_warnings"][0]["lines"] == [1, 2, 3]
    assert "reference_warnings" not in body


def test_retry_provider_error_keeps_first_variant(client, monkeypatch, caplog):
    song = create_song(client)
    result = json.dumps({"variants": [TAUTOLOGY_VARIANT], "note": None})
    calls = []

    def _call(system_prompt, user_prompt, transport=None):
        calls.append(user_prompt)
        if len(calls) == 1:
            return result
        raise AIServiceError("AI provider timed out")

    monkeypatch.setattr(ai, "request_completion", _call)

    with caplog.at_level("WARNING", logger="app.ai"):
        response = client.post(
            f"/songs/{song['id']}/continue-section",
            json={"section": "[VERSE]\nфонари и асфальт"},
        )

    assert response.status_code == 200
    assert len(calls) == 2
    body = response.json()
    assert body["variants"] == [TAUTOLOGY_VARIANT]
    assert [issue["code"] for issue in body["quality_warnings"]] == ["tautology"]
    assert "AI retry failed" in caplog.text


def test_retry_invalid_json_keeps_first_variant(client, monkeypatch):
    song = create_song(client)
    replies = [json.dumps({"variants": [TAUTOLOGY_VARIANT], "note": None}), "не JSON"]
    calls = []

    def _call(system_prompt, user_prompt, transport=None):
        calls.append(user_prompt)
        return replies[len(calls) - 1]

    monkeypatch.setattr(ai, "request_completion", _call)

    response = client.post(
        f"/songs/{song['id']}/continue-section",
        json={"section": "[VERSE]\nфонари и асфальт"},
    )

    assert response.status_code == 200
    assert len(calls) == 2
    assert response.json()["variants"] == [TAUTOLOGY_VARIANT]


def test_chat_quality_issues_trigger_retry_and_warning(client, monkeypatch):
    song = create_song(client)
    reply = {
        "reply": "переписал",
        "lyrics": "[VERSE]\nпустая ночная дорога\nшаги считают эти дороги",
    }
    calls = capture_completion(monkeypatch, json.dumps(reply))

    response = client.post(f"/songs/{song['id']}/chat", json={"message": "поправь"})

    assert response.status_code == 200
    assert len(calls) == 2
    assert "недочёты по тексту" in calls[1]
    assert [issue["code"] for issue in response.json()["quality_warnings"]] == [
        "self_rhyme"
    ]


def test_preset_rhyme_settings_drive_quality_warnings(client, monkeypatch):
    preset_id = create_reference_preset(
        rhyme_scheme="AABB", syllables_min=9, syllables_max=10
    )
    song = create_song(client, preset_id=preset_id)
    variant = "в окне горел холодный свет\nа на стене висела тишина"
    capture_completion(monkeypatch, json.dumps({"variants": [variant], "note": None}))

    response = client.post(
        f"/songs/{song['id']}/continue-section",
        json={"section": "[VERSE]\nфонари и асфальт"},
    )

    assert response.status_code == 200
    assert [issue["code"] for issue in response.json()["quality_warnings"]] == [
        "rhyme_scheme_mismatch",
        "syllable_out_of_range",
    ]


def test_quality_note_mentions_preset_rhyme_settings():
    assert "rhyme_scheme" in ai.QUALITY_NOTE
    assert "syllables_min" in ai.QUALITY_NOTE
