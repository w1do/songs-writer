import json
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from app import ai, auth
from app.ai import router as ai_router
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import Message, ReferenceText, SceneStep
from app.references import router as references_router
from app.scene import (
    EMPTY_BLOCK_MESSAGE,
    EMPTY_DESCRIPTION_MESSAGE,
    router as scene_router,
)
from app.services import reference_index
from app.services.ai import AIServiceError
from app.songs import router as songs_router

VALID_ANALYSIS = {
    "theme": "rainy city night",
    "emotion": "melancholy",
    "genre": "rap",
    "bpm": 92,
    "energy": 0.4,
    "structure": ["VERSE", "CHORUS", "VERSE", "CHORUS"],
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "admin_email", "admin@example.com")
    monkeypatch.setattr(settings, "admin_password", "correct-password")
    monkeypatch.setattr(settings, "session_secret", "test-secret")
    monkeypatch.setattr(settings, "track_scene_required", False)
    # Поиск референсов без сети: по умолчанию ничего не находит.
    monkeypatch.setattr(reference_index, "search", lambda *args, **kwargs: [])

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
                "reference_texts, rules, scene_steps CASCADE"
            )
        )

    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(songs_router)
    app.include_router(references_router)
    app.include_router(ai_router)
    app.include_router(scene_router)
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


def set_analysis(client, song):
    response = client.patch(
        f"/songs/{song['id']}", json={"analysis": VALID_ANALYSIS}
    )
    assert response.status_code == 200
    return response.json()


def put_scene(client, song, steps):
    return client.put(f"/songs/{song['id']}/scene", json={"steps": steps})


def scene_steps(response):
    assert response.status_code == 200, response.text
    return response.json()["steps"]


class FakeCompletion:
    """По очереди отдаёт ответы, последний повторяет; исключение поднимает как ошибку ИИ."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, system_prompt, user_prompt, transport=None):
        self.calls.append({"system": system_prompt, "user": user_prompt})
        response = (
            self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        )
        if isinstance(response, Exception):
            raise response
        return response

    def payload(self, index: int) -> dict:
        return json.loads(self.calls[index]["user"])


def block_response(text: str) -> str:
    return json.dumps({"text": text})


FULL_SCENE = [
    {"type": "Intro", "description": "тихий вход"},
    {"type": "Verse", "description": "первый куплет"},
    {"type": "Chorus", "description": "главный припев"},
]


def test_put_and_get_scene_keeps_order_and_repeated_types(client):
    song = create_song(client)

    response = put_scene(
        client,
        song,
        [
            {"type": "Intro", "description": "тихий вход"},
            {"type": "Verse", "description": "первый куплет"},
            {"type": "Chorus", "description": "главный припев"},
            {"type": "Verse", "description": "второй куплет"},
            {"type": "Chorus", "description": "повтор припева"},
            {"type": "Outro", "description": "затухание"},
        ],
    )

    body = response.json()
    assert response.status_code == 200
    assert body["song_id"] == song["id"]
    assert body["required"] is False
    assert [step["position"] for step in body["steps"]] == [0, 1, 2, 3, 4, 5]
    assert [step["type"] for step in body["steps"]] == [
        "Intro",
        "Verse",
        "Chorus",
        "Verse",
        "Chorus",
        "Outro",
    ]
    assert [step["description"] for step in body["steps"]] == [
        "тихий вход",
        "первый куплет",
        "главный припев",
        "второй куплет",
        "повтор припева",
        "затухание",
    ]
    assert body["is_complete"] is True
    assert body["incomplete_steps"] == []
    assert body["has_blocks"] is False
    assert all(step["block_text"] is None for step in body["steps"])

    fetched = client.get(f"/songs/{song['id']}/scene")
    assert fetched.json() == body


def test_scene_returns_required_flag_from_settings(client, monkeypatch):
    song = create_song(client)
    put_scene(client, song, FULL_SCENE)
    monkeypatch.setattr(settings, "track_scene_required", True)

    response = client.get(f"/songs/{song['id']}/scene")

    assert response.json()["required"] is True


def test_put_scene_rejects_unknown_type(client):
    song = create_song(client)

    response = put_scene(client, song, [{"type": "PreChorus", "description": "x"}])

    assert response.status_code == 422
    assert client.get(f"/songs/{song['id']}/scene").json()["steps"] == []


def test_put_scene_rejects_more_than_max_steps(client):
    song = create_song(client)
    steps = [{"type": "Verse", "description": "куплет"} for _ in range(31)]

    response = put_scene(client, song, steps)

    assert response.status_code == 422
    assert client.get(f"/songs/{song['id']}/scene").json()["steps"] == []


def test_put_scene_keeps_block_text_for_same_type_and_clears_on_type_change(client):
    song = create_song(client)
    steps = scene_steps(put_scene(client, song, FULL_SCENE))
    with SessionLocal() as db:
        db.get(SceneStep, steps[0]["id"]).block_text = "готовая строка\nвторая строка"
        db.commit()

    updated = scene_steps(
        put_scene(
            client,
            song,
            [
                {"id": steps[0]["id"], "type": "Intro", "description": "тихий вход"},
                {"type": "Outro", "description": "затухание"},
            ],
        )
    )

    assert updated[0]["id"] == steps[0]["id"]
    assert updated[0]["block_text"] == "готовая строка\nвторая строка"
    assert updated[1]["block_text"] is None
    assert client.get(f"/songs/{song['id']}/scene").json()["has_blocks"] is True

    changed = scene_steps(
        put_scene(
            client,
            song,
            [{"id": steps[0]["id"], "type": "Hook", "description": "теперь хук"}],
        )
    )

    assert changed[0]["id"] == steps[0]["id"]
    assert changed[0]["type"] == "Hook"
    assert changed[0]["block_text"] is None


def test_put_scene_treats_unknown_id_as_new_step(client):
    song = create_song(client)

    created = scene_steps(
        put_scene(client, song, [{"id": 999999, "type": "Outro", "description": "итог"}])
    )

    assert len(created) == 1
    assert created[0]["id"] != 999999
    assert created[0]["position"] == 0


def test_put_empty_scene_clears_steps(client):
    song = create_song(client)
    put_scene(client, song, FULL_SCENE)

    response = put_scene(client, song, [])

    assert response.status_code == 200
    assert response.json()["steps"] == []
    assert response.json()["is_complete"] is False
    assert response.json()["incomplete_steps"] == []


def test_generate_blocks_when_scene_is_empty(client):
    song = create_song(client)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "scene_required"
    assert detail["incomplete_steps"] == []
    assert detail["message"]


def test_generate_blocks_when_scene_is_incomplete(client, monkeypatch):
    song = create_song(client)
    steps = scene_steps(
        put_scene(
            client,
            song,
            [
                {"type": "Verse", "description": "первый куплет"},
                {"type": "Chorus", "description": ""},
                {"type": "Outro", "description": "   "},
            ],
        )
    )
    fake = FakeCompletion([block_response("x")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "scene_incomplete"
    assert detail["incomplete_steps"] == [
        {"id": steps[1]["id"], "position": 1, "type": "Chorus"},
        {"id": steps[2]["id"], "position": 2, "type": "Outro"},
    ]
    assert fake.calls == []


def test_generate_requires_analysis(client, monkeypatch):
    song = create_song(client)
    put_scene(client, song, FULL_SCENE)
    fake = FakeCompletion([block_response("текст")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    assert response.status_code == 409
    assert response.json()["detail"] == "Сначала проанализируйте идею"
    assert fake.calls == []


def test_generate_requires_reference_texts(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    put_scene(client, song, FULL_SCENE)
    with SessionLocal() as db:
        db.execute(
            delete(ReferenceText).where(
                ReferenceText.folder_id == song["reference_folder_id"]
            )
        )
        db.commit()
    fake = FakeCompletion([block_response("текст")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "reference_folder_empty"
    assert fake.calls == []


def test_draft_lyrics_requires_scene_when_flag_is_on(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    monkeypatch.setattr(settings, "track_scene_required", True)
    monkeypatch.setattr(
        ai, "request_completion", FakeCompletion([json.dumps({"variants": ["[Verse]\nтекст"]})])
    )

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scene_required"


def test_draft_lyrics_requires_complete_scene_when_flag_is_on(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    steps = scene_steps(
        put_scene(
            client,
            song,
            [
                {"type": "Verse", "description": "куплет"},
                {"type": "Chorus", "description": ""},
            ],
        )
    )
    monkeypatch.setattr(settings, "track_scene_required", True)
    monkeypatch.setattr(
        ai, "request_completion", FakeCompletion([json.dumps({"variants": ["[Verse]\nтекст"]})])
    )

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scene_incomplete"
    assert response.json()["detail"]["incomplete_steps"] == [
        {"id": steps[1]["id"], "position": 1, "type": "Chorus"}
    ]


def test_draft_lyrics_works_without_scene_when_flag_is_off(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    monkeypatch.setattr(settings, "track_scene_required", False)
    monkeypatch.setattr(
        ai, "request_completion", FakeCompletion([json.dumps({"variants": ["[Verse]\nтекст"]})])
    )

    response = client.post(f"/songs/{song['id']}/draft-lyrics")

    assert response.status_code == 200
    assert response.json() == {"variants": ["[Verse]\nтекст"]}


def test_improve_step_uses_only_description_and_keeps_scene(client, monkeypatch):
    song = create_song(client)
    scene = scene_steps(
        put_scene(
            client,
            song,
            [
                {"type": "Verse", "description": "куплет про двор"},
                {"type": "Chorus", "description": "припев про рассвет"},
            ],
        )
    )
    fake = FakeCompletion([json.dumps({"description": "Куплет про двор и утро."})])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/improve-step",
        json={"description": "куплет про двор, с ошипками"},
    )

    assert response.status_code == 200
    assert response.json() == {"description": "Куплет про двор и утро."}
    assert fake.calls[0]["user"] == "куплет про двор, с ошипками"
    assert "припев про рассвет" not in fake.calls[0]["user"]
    assert "припев про рассвет" not in fake.calls[0]["system"]
    after = client.get(f"/songs/{song['id']}/scene").json()["steps"]
    assert after == scene


def test_improve_step_rejects_blank_description(client, monkeypatch):
    song = create_song(client)
    fake = FakeCompletion([json.dumps({"description": "улучшено"})])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/improve-step", json={"description": "   "}
    )

    assert response.status_code == 422
    assert fake.calls == []


def test_improve_step_ai_error_keeps_scene(client, monkeypatch):
    song = create_song(client)
    scene = scene_steps(put_scene(client, song, FULL_SCENE))
    fake = FakeCompletion([AIServiceError("AI provider timed out")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/improve-step", json={"description": "тихий вход"}
    )

    assert response.status_code == 502
    assert client.get(f"/songs/{song['id']}/scene").json()["steps"] == scene


def test_improve_step_empty_result_returns_502_and_logs_error(client, monkeypatch):
    song = create_song(client)
    fake = FakeCompletion([json.dumps({"description": "   "})])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/improve-step", json={"description": "тихий вход"}
    )

    assert response.status_code == 502
    assert response.json()["detail"] == EMPTY_DESCRIPTION_MESSAGE
    with SessionLocal() as db:
        errors = db.scalars(
            select(Message).where(
                Message.song_id == uuid.UUID(song["id"]), Message.role == "error"
            )
        ).all()
    assert any(
        (message.message_metadata or {}).get("action") == "scene-improve"
        and message.content == EMPTY_DESCRIPTION_MESSAGE
        for message in errors
    )


def test_generate_writes_blocks_in_scene_order_with_previous_context(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    steps = scene_steps(put_scene(client, song, FULL_SCENE))
    fake = FakeCompletion(
        [
            block_response("первая строка входа"),
            block_response("куплет следует за входом"),
            block_response("припев собирает всё"),
        ]
    )
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    body = response.json()
    assert response.status_code == 200
    assert body["generated_step_ids"] == [step["id"] for step in steps]
    assert body["failed_step_id"] is None
    assert body["error"] is None
    assert len(fake.calls) == 3
    assert body["lyrics"] == (
        "[Intro]\nпервая строка входа\n\n"
        "[Verse]\nкуплет следует за входом\n\n"
        "[Chorus]\nприпев собирает всё"
    )
    assert [step["block_text"] for step in body["scene"]["steps"]] == [
        "первая строка входа",
        "куплет следует за входом",
        "припев собирает всё",
    ]
    assert body["scene"]["has_blocks"] is True

    second = fake.payload(1)
    assert [item["text"] for item in second["previous_blocks"]] == [
        "первая строка входа"
    ]
    assert [item["description"] for item in second["scene"]] == [
        "тихий вход",
        "первый куплет",
        "главный припев",
    ]
    assert second["step"] == {"position": 1, "type": "Verse", "description": "первый куплет"}
    assert second["song"]["analysis"]["theme"] == "rainy city night"
    assert "next_blocks" not in second

    third = fake.payload(2)
    assert [item["text"] for item in third["previous_blocks"]] == [
        "первая строка входа",
        "куплет следует за входом",
    ]


def test_generate_strips_suno_tags_from_ai_block(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    put_scene(client, song, [{"type": "Verse", "description": "куплет про дождь"}])
    fake = FakeCompletion(
        [block_response("[Verse]\nдождь стучит по крыше\nфонари считают шаги")]
    )
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={})

    body = response.json()
    assert response.status_code == 200
    assert body["lyrics"] == "[Verse]\nдождь стучит по крыше\nфонари считают шаги"
    assert body["scene"]["steps"][0]["block_text"] == (
        "дождь стучит по крыше\nфонари считают шаги"
    )


def test_generate_fails_step_when_block_is_empty_after_tag_stripping(
    client, monkeypatch
):
    song = create_song(client)
    set_analysis(client, song)
    steps = scene_steps(
        put_scene(
            client,
            song,
            [
                {"type": "Verse", "description": "первый куплет"},
                {"type": "Chorus", "description": "припев"},
            ],
        )
    )
    fake = FakeCompletion(
        [block_response("[Verse]\n[Chorus]"), block_response("припев")]
    )
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    body = response.json()
    assert response.status_code == 200
    assert body["generated_step_ids"] == []
    assert body["failed_step_id"] == steps[0]["id"]
    assert body["error"] == EMPTY_BLOCK_MESSAGE
    assert body["lyrics"] == ""
    assert [step["block_text"] for step in body["scene"]["steps"]] == [None, None]
    assert len(fake.calls) == 1


def test_generate_stops_on_ai_error_and_resume_continues(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    steps = scene_steps(put_scene(client, song, FULL_SCENE))
    failing = FakeCompletion(
        [
            block_response("первый блок"),
            AIServiceError("AI provider timed out"),
            block_response("не должен вызываться"),
        ]
    )
    monkeypatch.setattr(ai, "request_completion", failing)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    body = response.json()
    assert response.status_code == 200
    assert body["generated_step_ids"] == [steps[0]["id"]]
    assert body["failed_step_id"] == steps[1]["id"]
    assert body["error"] == "AI provider timed out"
    assert body["lyrics"] == "[Intro]\nпервый блок"
    assert len(failing.calls) == 2
    after_error = client.get(f"/songs/{song['id']}/scene").json()["steps"]
    assert [step["block_text"] for step in after_error] == [
        "первый блок",
        None,
        None,
    ]

    resumed = FakeCompletion(
        [block_response("второй блок"), block_response("третий блок")]
    )
    monkeypatch.setattr(ai, "request_completion", resumed)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "resume"})

    body = response.json()
    assert response.status_code == 200
    assert body["generated_step_ids"] == [steps[1]["id"], steps[2]["id"]]
    assert body["failed_step_id"] is None
    assert body["error"] is None
    assert body["lyrics"] == (
        "[Intro]\nпервый блок\n\n"
        "[Verse]\nвторой блок\n\n"
        "[Chorus]\nтретий блок"
    )
    assert len(resumed.calls) == 2
    assert [item["text"] for item in resumed.payload(0)["previous_blocks"]] == [
        "первый блок"
    ]


def test_generate_all_regenerates_every_block(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    put_scene(
        client,
        song,
        [
            {"type": "Verse", "description": "первый куплет"},
            {"type": "Chorus", "description": "припев"},
        ],
    )
    monkeypatch.setattr(
        ai,
        "request_completion",
        FakeCompletion(
            [block_response("старый куплет"), block_response("старый припев")]
        ),
    )
    client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    fake = FakeCompletion([block_response("новый куплет"), block_response("новый припев")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(f"/songs/{song['id']}/scene/generate", json={"mode": "all"})

    body = response.json()
    assert response.status_code == 200
    assert body["lyrics"] == "[Verse]\nновый куплет\n\n[Chorus]\nновый припев"
    assert len(fake.calls) == 2
    assert all(
        "старый" not in (step["block_text"] or "") for step in body["scene"]["steps"]
    )


def test_regenerate_uses_neighbours_and_keeps_other_blocks(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    steps = scene_steps(put_scene(client, song, FULL_SCENE))
    with SessionLocal() as db:
        for step, value in zip(steps, ("первый", "второй", "третий"), strict=True):
            db.get(SceneStep, step["id"]).block_text = value
        db.commit()
    fake = FakeCompletion([block_response("переписанный второй")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/steps/{steps[1]['id']}/regenerate"
    )

    body = response.json()
    assert response.status_code == 200
    payload = fake.payload(0)
    assert [item["text"] for item in payload["previous_blocks"]] == ["первый"]
    assert [item["text"] for item in payload["next_blocks"]] == ["третий"]
    assert payload["instruction"].startswith("Перепиши")
    assert body["lyrics"] == (
        "[Intro]\nпервый\n\n[Verse]\nпереписанный второй\n\n[Chorus]\nтретий"
    )
    assert [step["block_text"] for step in body["scene"]["steps"]] == [
        "первый",
        "переписанный второй",
        "третий",
    ]


def test_regenerate_ai_error_keeps_old_block(client, monkeypatch):
    song = create_song(client)
    set_analysis(client, song)
    steps = scene_steps(put_scene(client, song, [{"type": "Verse", "description": "куплет"}]))
    with SessionLocal() as db:
        db.get(SceneStep, steps[0]["id"]).block_text = "старый текст"
        db.commit()
    fake = FakeCompletion([AIServiceError("AI provider timed out")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/steps/{steps[0]['id']}/regenerate"
    )

    assert response.status_code == 502
    after = client.get(f"/songs/{song['id']}/scene").json()["steps"]
    assert after[0]["block_text"] == "старый текст"


def test_regenerate_returns_502_for_empty_block_and_keeps_old_text(
    client, monkeypatch
):
    song = create_song(client)
    set_analysis(client, song)
    steps = scene_steps(
        put_scene(
            client,
            song,
            [
                {"type": "Verse", "description": "куплет"},
                {"type": "Chorus", "description": "припев"},
            ],
        )
    )
    with SessionLocal() as db:
        db.get(SceneStep, steps[0]["id"]).block_text = "старый текст"
        db.commit()
    fake = FakeCompletion([block_response("[Verse]")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/steps/{steps[0]['id']}/regenerate"
    )

    assert response.status_code == 502
    assert response.json()["detail"] == EMPTY_BLOCK_MESSAGE
    after = client.get(f"/songs/{song['id']}/scene").json()["steps"]
    assert after[0]["block_text"] == "старый текст"


def test_regenerate_requires_analysis(client, monkeypatch):
    song = create_song(client)
    steps = scene_steps(
        put_scene(client, song, [{"type": "Verse", "description": "куплет"}])
    )
    with SessionLocal() as db:
        db.get(SceneStep, steps[0]["id"]).block_text = "старый текст"
        db.commit()
    fake = FakeCompletion([block_response("новый текст")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{song['id']}/scene/steps/{steps[0]['id']}/regenerate"
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Сначала проанализируйте идею"
    assert fake.calls == []


def test_regenerate_rejects_step_of_another_song(client, monkeypatch):
    first = create_song(client)
    set_analysis(client, first)
    put_scene(client, first, FULL_SCENE)
    second = create_song(client)
    foreign = scene_steps(put_scene(client, second, FULL_SCENE))
    fake = FakeCompletion([block_response("текст")])
    monkeypatch.setattr(ai, "request_completion", fake)

    response = client.post(
        f"/songs/{first['id']}/scene/steps/{foreign[0]['id']}/regenerate"
    )

    assert response.status_code == 404
    assert fake.calls == []
