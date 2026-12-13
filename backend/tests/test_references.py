import io
import uuid

import docx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import auth, songs
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import Song
from app.references import router as references_router
from app.services import reference_index
from app.songs import router as songs_router


class FakeIndex:
    def __init__(self):
        self.indexed: list[tuple[int, int, str, str]] = []
        self.deleted_references: list[int] = []
        self.deleted_folders: list[int] = []
        self.orphan_calls: list[tuple[int, set[int]]] = []
        self.chunks = 3
        self.fail_with: str | None = None

    def index_reference(self, reference_id, folder_id, title, text):
        if self.fail_with is not None:
            raise reference_index.ReferenceIndexError(self.fail_with)
        self.indexed.append((reference_id, folder_id, title, text))
        return self.chunks

    def delete_reference(self, reference_id):
        self.deleted_references.append(reference_id)

    def delete_folder(self, folder_id):
        self.deleted_folders.append(folder_id)

    def remove_orphans(self, folder_id, keep_reference_ids):
        self.orphan_calls.append((folder_id, set(keep_reference_ids)))
        return 0


@pytest.fixture
def index(monkeypatch):
    fake = FakeIndex()
    monkeypatch.setattr(reference_index, "index_reference", fake.index_reference)
    monkeypatch.setattr(reference_index, "delete_reference", fake.delete_reference)
    monkeypatch.setattr(reference_index, "delete_folder", fake.delete_folder)
    monkeypatch.setattr(reference_index, "remove_orphans", fake.remove_orphans)
    return fake


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "admin_email", "admin@example.com")
    monkeypatch.setattr(settings, "admin_password", "correct-password")
    monkeypatch.setattr(settings, "session_secret", "test-secret")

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
    app.include_router(references_router)
    app.include_router(songs_router)
    test_client = TestClient(app)
    response = test_client.post(
        "/auth/login",
        json={"email": "admin@example.com", "password": "correct-password"},
    )
    assert response.status_code == 200
    return test_client


def create_folder(client, name=None):
    response = client.post(
        "/reference-folders", json={"name": name or f"RAP {uuid.uuid4().hex[:8]}"}
    )
    assert response.status_code == 201
    return response.json()


def paste_text(client, folder_id, text_value, title=None):
    payload = {"text": text_value}
    if title is not None:
        payload["title"] = title
    return client.post(f"/reference-folders/{folder_id}/texts", json=payload)


def upload(client, folder_id, files, title=None):
    data = {"title": title} if title is not None else None
    return client.post(
        f"/reference-folders/{folder_id}/texts/upload", files=files, data=data
    )


def make_docx(value):
    document = docx.Document()
    document.add_paragraph(value)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_pdf(value):
    stream = f"BT /F1 12 Tf 72 720 Td ({value}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode()
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def test_folder_crud_returns_counts(client, index):
    created = client.post("/reference-folders", json={"name": "RAP"})

    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "RAP"
    assert body["texts_count"] == 0
    assert body["songs_count"] == 0
    assert body["index_status"] == "idle"
    assert body["index_error"] is None
    assert body["indexed_at"] is None
    assert body["created_at"]

    duplicate = client.post("/reference-folders", json={"name": "RAP"})
    assert duplicate.status_code == 409

    renamed = client.patch(
        f"/reference-folders/{body['id']}", json={"name": "RAP 2026"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "RAP 2026"

    other = create_folder(client, name="Pop")
    conflict = client.patch(
        f"/reference-folders/{body['id']}", json={"name": other["name"]}
    )
    assert conflict.status_code == 409

    listing = client.get("/reference-folders")
    assert listing.status_code == 200
    assert {item["name"] for item in listing.json()} == {"RAP 2026", "Pop"}

    deleted = client.delete(f"/reference-folders/{body['id']}")
    assert deleted.status_code == 204
    assert client.get("/reference-folders").json() == [other]


def test_folders_require_session(client, index):
    client.cookies.clear()

    assert client.get("/reference-folders").status_code == 401
    assert client.post("/reference-folders", json={"name": "RAP"}).status_code == 401


def test_paste_text_uses_first_line_as_title_and_indexes(client, index):
    folder = create_folder(client)

    response = paste_text(
        client, folder["id"], "\n\n  Первая строка куплета\nвторая строка"
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Первая строка куплета"
    assert body["source"] == "paste"
    assert body["filename"] is None
    assert body["text"] == "Первая строка куплета\nвторая строка"
    assert body["preview"] == "Первая строка куплета вторая строка"
    assert body["chars_count"] == len(body["text"])
    assert body["index_status"] == "indexed"
    assert body["chunks_count"] == index.chunks
    assert index.indexed == [
        (body["id"], folder["id"], "Первая строка куплета", body["text"])
    ]

    folder_after = client.get("/reference-folders").json()[0]
    assert folder_after["texts_count"] == 1


def test_paste_text_builds_style_profile(client, index):
    folder = create_folder(client)
    value = (
        "[Куплет 1]\n"
        "Я иду к тебе домой\n"
        "Словно город стал стеной\n"
        "За спиной гудят дороги\n"
        "И сбиваются с тревоги"
    )

    response = paste_text(client, folder["id"], value)

    assert response.status_code == 201
    profile = response.json()["style_profile"]
    assert profile["version"] == 1
    assert profile["lines"] == 4
    assert profile["rhyme"]["dominant_scheme"] == "AABB"
    assert profile["summary"]
    stored = client.get(f"/reference-texts/{response.json()['id']}").json()
    assert stored["style_profile"] == profile


def test_client_profile_is_read_only(client, index):
    folder = create_folder(client)

    response = client.post(
        f"/reference-folders/{folder['id']}/texts",
        json={"text": "одна строка без рифмы", "style_profile": {"version": 9}},
    )

    assert response.status_code == 201
    assert response.json()["style_profile"]["version"] == 1


def test_patch_text_rebuilds_style_profile(client, index):
    folder = create_folder(client)
    created = paste_text(client, folder["id"], "первая строка\nвторая строка").json()
    assert created["style_profile"]["lines"] == 2

    updated = client.patch(
        f"/reference-texts/{created['id']}",
        json={"text": "[Припев]\nЯ иду к тебе домой\nСловно город стал стеной"},
    )

    assert updated.status_code == 200
    profile = updated.json()["style_profile"]
    assert profile["sections"] == 1
    assert profile["lines"] == 2
    assert profile["rhyme"]["dominant_scheme"] == "AABB"


def test_title_only_patch_keeps_style_profile(client, index):
    folder = create_folder(client)
    created = paste_text(client, folder["id"], "первая строка\nвторая строка").json()

    renamed = client.patch(
        f"/reference-texts/{created['id']}", json={"title": "Новое имя"}
    )

    assert renamed.status_code == 200
    assert renamed.json()["style_profile"] == created["style_profile"]


def test_paste_text_truncates_default_title_to_60_chars(client, index):
    folder = create_folder(client)

    body = paste_text(client, folder["id"], "а" * 80).json()

    assert body["title"] == "а" * 60


def test_paste_explicit_title_and_blank_text_validation(client, index):
    folder = create_folder(client)

    explicit = paste_text(client, folder["id"], "текст", title="Подпись")

    assert explicit.status_code == 201
    assert explicit.json()["title"] == "Подпись"
    assert paste_text(client, folder["id"], "   ").status_code == 422


def test_text_list_has_preview_without_full_text(client, index):
    folder = create_folder(client)
    value = "Строка\n" * 60
    created = paste_text(client, folder["id"], value, title="Длинный").json()

    response = client.get(f"/reference-folders/{folder['id']}/texts")

    assert response.status_code == 200
    item = response.json()[0]
    assert set(item) == {
        "id",
        "folder_id",
        "title",
        "source",
        "filename",
        "preview",
        "chars_count",
        "index_status",
        "index_error",
        "chunks_count",
        "created_at",
        "updated_at",
    }
    assert "text" not in item
    assert "\n" not in item["preview"]
    assert len(item["preview"]) <= 200
    assert item["chars_count"] == len(created["text"])


def test_get_and_patch_text(client, index):
    folder = create_folder(client)
    created = paste_text(client, folder["id"], "первый вариант").json()

    response = client.get(f"/reference-texts/{created['id']}")
    assert response.status_code == 200
    assert response.json()["text"] == "первый вариант"

    calls_before = len(index.indexed)
    title_only = client.patch(
        f"/reference-texts/{created['id']}", json={"title": "Новое имя"}
    )
    assert title_only.status_code == 200
    assert title_only.json()["title"] == "Новое имя"
    assert len(index.indexed) == calls_before

    updated = client.patch(
        f"/reference-texts/{created['id']}", json={"text": "обновлённый текст"}
    )
    assert updated.status_code == 200
    assert updated.json()["text"] == "обновлённый текст"
    assert updated.json()["index_status"] == "indexed"
    assert len(index.indexed) == calls_before + 1
    assert index.indexed[-1][3] == "обновлённый текст"
    assert (
        client.get(f"/reference-texts/{created['id']}").json()["text"]
        == "обновлённый текст"
    )


def test_patch_text_index_error_keeps_text(client, index):
    folder = create_folder(client)
    created = paste_text(client, folder["id"], "исходный текст").json()
    index.fail_with = "Qdrant недоступен"

    response = client.patch(
        f"/reference-texts/{created['id']}", json={"text": "новый текст"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "новый текст"
    assert body["index_status"] == "error"
    assert body["index_error"] == "Qdrant недоступен"
    assert body["chunks_count"] == index.chunks
    stored = client.get(f"/reference-texts/{created['id']}").json()
    assert stored["text"] == "новый текст"
    assert stored["index_status"] == "error"


def test_create_text_index_error_still_saves_text(client, index):
    folder = create_folder(client)
    index.fail_with = "Qdrant недоступен"

    response = paste_text(client, folder["id"], "текст без индекса")

    assert response.status_code == 201
    body = response.json()
    assert body["text"] == "текст без индекса"
    assert body["index_status"] == "error"
    assert body["index_error"] == "Qdrant недоступен"
    assert body["chunks_count"] == 0


def test_text_index_error_marks_folder_and_next_edit_indexes_it(client, index):
    folder = create_folder(client)
    index.fail_with = "Qdrant недоступен"

    created = paste_text(client, folder["id"], "текст без индекса").json()

    broken = client.get("/reference-folders").json()[0]
    assert broken["index_status"] == "error"
    assert broken["index_error"] == "Qdrant недоступен"

    index.fail_with = None
    fixed = client.patch(
        f"/reference-texts/{created['id']}", json={"text": "исправленный текст"}
    )

    assert fixed.status_code == 200
    assert fixed.json()["index_status"] == "indexed"
    healed = client.get("/reference-folders").json()[0]
    assert healed["index_status"] == "indexed"
    assert healed["index_error"] is None


def test_folder_error_is_cleared_by_successful_reindex(client, index):
    folder = create_folder(client)
    index.fail_with = "Qdrant недоступен"
    paste_text(client, folder["id"], "текст без индекса")
    assert client.get("/reference-folders").json()[0]["index_status"] == "error"

    index.fail_with = None
    response = client.post(f"/reference-folders/{folder['id']}/reindex")

    assert response.status_code == 202
    healed = client.get("/reference-folders").json()[0]
    assert healed["index_status"] == "indexed"
    assert healed["index_error"] is None


def test_folder_stays_error_while_another_text_fails(client, index):
    folder = create_folder(client)
    index.fail_with = "Qdrant недоступен"
    paste_text(client, folder["id"], "сломанный текст", title="Сломанный")

    index.fail_with = None
    fixed = paste_text(client, folder["id"], "хороший текст", title="Хороший")

    assert fixed.status_code == 201
    assert fixed.json()["index_status"] == "indexed"
    assert client.get("/reference-folders").json()[0]["index_status"] == "error"


def test_delete_text_removes_index_points(client, index):
    folder = create_folder(client)
    created = paste_text(client, folder["id"], "удалить").json()

    response = client.delete(f"/reference-texts/{created['id']}")

    assert response.status_code == 204
    assert index.deleted_references == [created["id"]]
    assert client.get(f"/reference-texts/{created['id']}").status_code == 404


def test_upload_txt_utf8_and_cp1251(client, index):
    folder = create_folder(client)

    utf8 = upload(
        client,
        folder["id"],
        [("files", ("verse.txt", "Рэп текст".encode(), "text/plain"))],
        title="Куплет",
    )
    assert utf8.status_code == 201
    text_item = utf8.json()["items"][0]
    assert utf8.json()["errors"] == []
    assert text_item["title"] == "Куплет"
    assert text_item["source"] == "file"
    assert text_item["filename"] == "verse.txt"
    assert text_item["text"] == "Рэп текст"

    cp1251 = upload(
        client,
        folder["id"],
        [("files", ("hook.txt", "Припев".encode("cp1251"), "text/plain"))],
    )
    assert cp1251.status_code == 201
    assert cp1251.json()["items"][0]["text"] == "Припев"
    assert cp1251.json()["items"][0]["title"] == "hook"


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("verse.docx", make_docx("Docx reference line")),
        ("verse.pdf", make_pdf("Pdf reference line")),
        (
            "verse.rtf",
            b"{\\rtf1\\ansi{\\fonttbl\\f0 Arial;}\\f0 Rtf reference line\\par}",
        ),
        ("VERSE.TXT", b"upper extension"),
    ],
)
def test_upload_supported_formats(client, index, filename, content):
    folder = create_folder(client)

    response = upload(client, folder["id"], [("files", (filename, content, ""))])

    assert response.status_code == 201
    body = response.json()
    assert body["errors"] == []
    assert "reference line" in body["items"][0]["text"].lower() or (
        body["items"][0]["text"] == "upper extension"
    )
    assert body["items"][0]["filename"] == filename


def test_upload_unsupported_format_returns_422(client, index):
    folder = create_folder(client)

    response = upload(
        client, folder["id"], [("files", ("song.exe", b"binary", ""))]
    )

    assert response.status_code == 422
    body = response.json()
    assert body["items"] == []
    assert body["errors"][0]["filename"] == "song.exe"
    assert body["errors"][0]["code"] == "unsupported_format"
    assert "txt" in body["errors"][0]["message"]


def test_upload_empty_file_returns_422(client, index):
    folder = create_folder(client)

    response = upload(client, folder["id"], [("files", ("empty.txt", b"", ""))])

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "empty_file"


def test_upload_too_large_file_returns_422(client, index):
    folder = create_folder(client)
    content = b"a" * (5 * 1024 * 1024 + 1)

    response = upload(client, folder["id"], [("files", ("big.txt", content, ""))])

    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "too_large"


def test_upload_keeps_valid_files_and_reports_errors(client, index):
    folder = create_folder(client)

    response = upload(
        client,
        folder["id"],
        [
            ("files", ("good.txt", b"good text", "")),
            ("files", ("bad.exe", b"binary", "")),
        ],
    )

    assert response.status_code == 201
    body = response.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["title"] == "good"
    assert len(body["errors"]) == 1
    assert body["errors"][0]["code"] == "unsupported_format"


def test_upload_title_with_several_files_returns_422(client, index):
    folder = create_folder(client)

    response = upload(
        client,
        folder["id"],
        [
            ("files", ("first.txt", b"one", "")),
            ("files", ("second.txt", b"two", "")),
        ],
        title="Общий",
    )

    assert response.status_code == 422
    assert client.get(f"/reference-folders/{folder['id']}/texts").json() == []


def test_delete_folder_removes_index_and_unlinks_song(client, index):
    folder = create_folder(client)
    song = client.post(
        "/songs",
        json={"idea": "ночной город", "reference_folder_id": folder["id"]},
    ).json()

    response = client.delete(f"/reference-folders/{folder['id']}")

    assert response.status_code == 204
    assert index.deleted_folders == [folder["id"]]
    stored = client.get(f"/songs/{song['id']}").json()
    assert stored["reference_folder_id"] is None
    assert stored["reference_folder_name"] is None


def test_reindex_folder_success(client, index):
    folder = create_folder(client)
    first = paste_text(client, folder["id"], "первый").json()
    second = paste_text(client, folder["id"], "второй").json()

    response = client.post(f"/reference-folders/{folder['id']}/reindex")

    assert response.status_code == 202
    assert response.json()["index_status"] == "indexing"
    folder_after = client.get("/reference-folders").json()[0]
    assert folder_after["index_status"] == "indexed"
    assert folder_after["index_error"] is None
    assert folder_after["indexed_at"] is not None
    assert index.orphan_calls[-1] == (folder["id"], {first["id"], second["id"]})
    assert client.get(f"/reference-texts/{first['id']}").json()["index_status"] == (
        "indexed"
    )


def test_reindex_folder_error_keeps_previous_index(client, index):
    folder = create_folder(client)
    created = paste_text(client, folder["id"], "исходный").json()
    index.fail_with = "Qdrant недоступен"

    response = client.post(f"/reference-folders/{folder['id']}/reindex")

    assert response.status_code == 202
    folder_after = client.get("/reference-folders").json()[0]
    assert folder_after["index_status"] == "error"
    assert "Qdrant недоступен" in folder_after["index_error"]
    stored = client.get(f"/reference-texts/{created['id']}").json()
    assert stored["index_status"] == "error"
    assert stored["chunks_count"] == index.chunks


def test_song_requires_existing_reference_folder(client, index):
    missing = client.post("/songs", json={"idea": "идея"})
    assert missing.status_code == 422

    folder = create_folder(client)
    unknown = client.post(
        "/songs",
        json={"idea": "идея", "reference_folder_id": folder["id"] + 999},
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "Папка референсов не найдена"

    created = client.post(
        "/songs",
        json={"idea": "идея", "reference_folder_id": folder["id"]},
    )
    assert created.status_code == 201
    assert created.json()["reference_folder_id"] == folder["id"]
    assert created.json()["reference_folder_name"] == folder["name"]


def test_patch_song_changes_reference_folder(client, index):
    first = create_folder(client, name="RAP")
    second = create_folder(client, name="Pop")
    song = client.post(
        "/songs", json={"idea": "идея", "reference_folder_id": first["id"]}
    ).json()

    response = client.patch(
        f"/songs/{song['id']}", json={"reference_folder_id": second["id"]}
    )

    assert response.status_code == 200
    assert response.json()["reference_folder_id"] == second["id"]
    assert response.json()["reference_folder_name"] == "Pop"
    assert (
        client.patch(
            f"/songs/{song['id']}", json={"reference_folder_id": None}
        ).status_code
        == 422
    )


def test_reference_song_does_not_require_folder(client, index, monkeypatch):
    monkeypatch.setattr(songs, "run_reference_analysis", lambda *args: None)

    response = client.post(
        "/songs/reference",
        files={"file": ("beat.mp3", b"fake audio", "audio/mpeg")},
    )

    assert response.status_code == 201
    assert response.json()["kind"] == "reference"
    assert response.json()["title"] == "beat.mp3"


def test_reference_folder_name_available_for_stored_song(client, index):
    folder = create_folder(client, name="RAP")
    song = client.post(
        "/songs", json={"idea": "идея", "reference_folder_id": folder["id"]}
    ).json()

    with SessionLocal() as db:
        stored = db.get(Song, uuid.UUID(song["id"]))
        assert stored.reference_folder_name == "RAP"
