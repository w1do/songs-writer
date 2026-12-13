import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import auth
from app.config import settings
from app.database import Base, engine
from app.rules import router as rules_router


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "admin_email", "admin@example.com")
    monkeypatch.setattr(settings, "admin_password", "correct-password")
    monkeypatch.setattr(settings, "session_secret", "test-secret")

    Base.metadata.create_all(bind=engine)
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE rules CASCADE"))

    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(rules_router)
    test_client = TestClient(app)
    response = test_client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    assert response.status_code == 200
    return test_client


def create_rule(client, **overrides):
    payload = {
        "category": "rhyme",
        "title": "Неточные рифмы",
        "text": "Предпочитай ассонансные рифмы точным.",
        **overrides,
    }
    response = client.post("/rules", json=payload)
    assert response.status_code == 201
    return response.json()


def test_rule_categories_returns_fixed_set(client):
    response = client.get("/rules/categories")

    assert response.status_code == 200
    body = response.json()
    assert [item["key"] for item in body] == [
        "forbidden_verbs",
        "forbidden_words",
        "rhyme",
        "line_length",
        "structure",
        "style",
        "banned_words",
    ]
    assert body[0]["label"] == "Запрещённые и лишние глаголы"


def test_create_rule_returns_defaults(client):
    created = client.post(
        "/rules",
        json={"category": "style", "title": "Разговорная подача", "text": "Пиши как говоришь."},
    )

    assert created.status_code == 201
    body = created.json()
    assert body["category"] == "style"
    assert body["source"] is None
    assert body["is_active"] is True
    assert body["is_default"] is False
    assert body["position"] == 0


def test_create_rule_with_unknown_category_returns_422(client):
    response = client.post(
        "/rules",
        json={"category": "unknown", "title": "Правило", "text": "Текст"},
    )

    assert response.status_code == 422


@pytest.mark.parametrize("payload", [{"title": "  ", "text": "текст"}, {"title": "т", "text": "   "}])
def test_create_rule_with_blank_fields_returns_422(client, payload):
    response = client.post("/rules", json={"category": "rhyme", **payload})

    assert response.status_code == 422
    assert client.get("/rules").json() == []


def test_list_rules_sorts_by_category_and_position(client):
    create_rule(client, category="style", title="Стиль 2", position=2)
    create_rule(client, category="style", title="Стиль 0", position=0)
    create_rule(client, category="forbidden_verbs", title="Глагол", position=1)

    response = client.get("/rules")

    assert response.status_code == 200
    assert [item["title"] for item in response.json()] == [
        "Глагол",
        "Стиль 0",
        "Стиль 2",
    ]


def test_patch_rule_updates_fields(client):
    created = create_rule(client, source="Википедия: «Рифма»", is_default=True)

    response = client.patch(
        f"/rules/{created['id']}",
        json={
            "title": "Внутренние рифмы",
            "text": "Связывай строки внутренней рифмой.",
            "category": "line_length",
            "position": 3,
            "is_active": False,
            "source": None,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Внутренние рифмы"
    assert body["text"] == "Связывай строки внутренней рифмой."
    assert body["category"] == "line_length"
    assert body["position"] == 3
    assert body["is_active"] is False
    assert body["is_default"] is True
    assert body["source"] is None


def test_patch_rule_with_unknown_category_returns_422(client):
    created = create_rule(client)

    response = client.patch(f"/rules/{created['id']}", json={"category": "bad"})

    assert response.status_code == 422


def test_delete_rule_and_missing_rule(client):
    created = create_rule(client)

    assert client.delete(f"/rules/{created['id']}").status_code == 204
    assert client.get("/rules").json() == []
    assert client.delete(f"/rules/{created['id']}").status_code == 404
    assert client.patch(f"/rules/{created['id']}", json={"title": "x"}).status_code == 404


def test_rules_require_session(client):
    client.cookies.clear()

    assert client.get("/rules").status_code == 401
    assert client.get("/rules/categories").status_code == 401
