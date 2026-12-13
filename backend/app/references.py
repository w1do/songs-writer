import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import require_session
from app.database import SessionLocal, get_db
from app.models import ReferenceFolder, ReferenceText, Song
from app.schemas import (
    ReferenceFolderCreate,
    ReferenceFolderRead,
    ReferenceFolderUpdate,
    ReferenceTextCreate,
    ReferenceTextListItem,
    ReferenceTextRead,
    ReferenceTextUpdate,
    ReferenceUploadError,
    ReferenceUploadResponse,
)
from app.services import reference_index, reference_profile
from app.services.parsing import MAX_FILE_BYTES, ReferenceParseError, extract_text

router = APIRouter(dependencies=[Depends(require_session)])
logger = logging.getLogger(__name__)

PASTE_TITLE_LIMIT = 60
PREVIEW_LIMIT = 200


def _get_folder(db: Session, folder_id: int) -> ReferenceFolder:
    folder = db.get(ReferenceFolder, folder_id)
    if folder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Папка не найдена"
        )
    return folder


def _get_text(db: Session, text_id: int) -> ReferenceText:
    text = db.get(ReferenceText, text_id)
    if text is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Референс не найден"
        )
    return text


def _ensure_name_is_free(
    db: Session, name: str, folder_id: int | None = None
) -> None:
    query = select(ReferenceFolder.id).where(ReferenceFolder.name == name)
    if folder_id is not None:
        query = query.where(ReferenceFolder.id != folder_id)
    if db.scalar(query) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Папка с таким названием уже существует",
        )


def _folder_read(db: Session, folder: ReferenceFolder) -> ReferenceFolderRead:
    texts_count = db.scalar(
        select(func.count())
        .select_from(ReferenceText)
        .where(ReferenceText.folder_id == folder.id)
    )
    songs_count = db.scalar(
        select(func.count()).select_from(Song).where(Song.reference_folder_id == folder.id)
    )
    return ReferenceFolderRead(
        id=folder.id,
        name=folder.name,
        texts_count=texts_count or 0,
        songs_count=songs_count or 0,
        index_status=folder.index_status,
        index_error=folder.index_error,
        indexed_at=folder.indexed_at,
        created_at=folder.created_at,
    )


def _preview(value: str) -> str:
    return " ".join(value.split())[:PREVIEW_LIMIT]


def _text_list_item(text: ReferenceText) -> ReferenceTextListItem:
    return ReferenceTextListItem(
        id=text.id,
        folder_id=text.folder_id,
        title=text.title,
        source=text.source,
        filename=text.filename,
        preview=_preview(text.text),
        chars_count=len(text.text),
        index_status=text.index_status,
        index_error=text.index_error,
        chunks_count=text.chunks_count,
        created_at=text.created_at,
        updated_at=text.updated_at,
    )


def _text_read(text: ReferenceText) -> ReferenceTextRead:
    return ReferenceTextRead(
        **_text_list_item(text).model_dump(),
        text=text.text,
        style_profile=text.style_profile,
    )


def _apply_profile(text: ReferenceText) -> None:
    """Пересчитать профиль рифмовки; сбой разбора не мешает сохранению текста."""
    try:
        text.style_profile = reference_profile.build_profile(text.text)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Reference style profile failed for text %s: %s",
            text.id,
            type(exc).__name__,
        )
        text.style_profile = None


def _default_title(text: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line[:PASTE_TITLE_LIMIT]
    return "Без названия"


def _title_from_filename(filename: str) -> str:
    return Path(filename).stem.strip()[:300] or "Без названия"


def _apply_index(text: ReferenceText) -> str | None:
    try:
        chunks = reference_index.index_reference(
            text.id, text.folder_id, text.title, text.text
        )
    except reference_index.ReferenceIndexError as exc:
        text.index_status = "error"
        text.index_error = str(exc)
        return str(exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Reference indexing failed for text %s: %s",
            text.id,
            type(exc).__name__,
        )
        message = "Не удалось обновить индекс. Попробуйте переиндексировать папку."
        text.index_status = "error"
        text.index_error = message
        return message
    text.index_status = "indexed"
    text.index_error = None
    text.chunks_count = chunks
    text.indexed_at = datetime.now(timezone.utc)
    return None


def _sync_folder_index_status(
    db: Session, text: ReferenceText, error: str | None
) -> None:
    """Обновить статус папки по итогу индексации одного текста.

    Ошибка текста помечает папку ошибкой, успешная индексация снимает ошибку,
    когда ни один текст папки больше не падает. Статус 'indexing' у запущенной
    фоновой переиндексации не перебиваем.
    """
    folder = db.get(ReferenceFolder, text.folder_id)
    if folder is None or folder.index_status == "indexing":
        return
    if error is not None:
        folder.index_status = "error"
        folder.index_error = error
        return
    if folder.index_status != "error":
        return
    db.flush()
    failed_text = db.scalar(
        select(ReferenceText.id)
        .where(
            ReferenceText.folder_id == folder.id,
            ReferenceText.index_status == "error",
        )
        .limit(1)
    )
    if failed_text is None:
        folder.index_status = "indexed"
        folder.index_error = None


def _index_text(db: Session, text: ReferenceText) -> None:
    error = _apply_index(text)
    _sync_folder_index_status(db, text, error)
    db.commit()
    db.refresh(text)


def reindex_reference_folder(folder_id: int) -> None:
    """Переиндексировать папку в своей сессии; вызывается из BackgroundTasks."""
    with SessionLocal() as db:
        folder = db.get(ReferenceFolder, folder_id)
        if folder is None:
            return
        texts = list(
            db.scalars(
                select(ReferenceText).where(ReferenceText.folder_id == folder_id)
            ).all()
        )
        errors: list[str] = []
        for text in texts:
            _apply_profile(text)
            error = _apply_index(text)
            if error is not None:
                errors.append(f"«{text.title}»: {error}")
        try:
            reference_index.remove_orphans(folder_id, {text.id for text in texts})
        except reference_index.ReferenceIndexError as exc:
            errors.append(str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Reference index cleanup failed for folder %s: %s",
                folder_id,
                type(exc).__name__,
            )
            errors.append("Не удалось удалить устаревшие фрагменты индекса.")
        if errors:
            folder.index_status = "error"
            folder.index_error = "; ".join(errors)[:500]
        else:
            folder.index_status = "indexed"
            folder.index_error = None
            folder.indexed_at = datetime.now(timezone.utc)
        db.commit()


@router.get("/reference-folders", response_model=list[ReferenceFolderRead])
def list_reference_folders(db: Session = Depends(get_db)):
    folders = db.scalars(
        select(ReferenceFolder).order_by(ReferenceFolder.created_at, ReferenceFolder.id)
    ).all()
    return [_folder_read(db, folder) for folder in folders]


@router.post(
    "/reference-folders",
    status_code=status.HTTP_201_CREATED,
    response_model=ReferenceFolderRead,
)
def create_reference_folder(
    body: ReferenceFolderCreate, db: Session = Depends(get_db)
):
    _ensure_name_is_free(db, body.name)
    folder = ReferenceFolder(name=body.name)
    db.add(folder)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Папка с таким названием уже существует",
        ) from exc
    db.refresh(folder)
    return _folder_read(db, folder)


@router.patch("/reference-folders/{folder_id}", response_model=ReferenceFolderRead)
def update_reference_folder(
    folder_id: int, body: ReferenceFolderUpdate, db: Session = Depends(get_db)
):
    folder = _get_folder(db, folder_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("name") is not None:
        _ensure_name_is_free(db, changes["name"], folder.id)
        folder.name = changes["name"]
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Папка с таким названием уже существует",
        ) from exc
    db.refresh(folder)
    return _folder_read(db, folder)


@router.delete("/reference-folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reference_folder(folder_id: int, db: Session = Depends(get_db)):
    folder = _get_folder(db, folder_id)
    try:
        reference_index.delete_folder(folder.id)
    except reference_index.ReferenceIndexError as exc:
        logger.warning("Reference index cleanup failed: %s", exc)
    db.delete(folder)
    db.commit()


@router.post(
    "/reference-folders/{folder_id}/reindex",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ReferenceFolderRead,
)
def reindex_folder(
    folder_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    folder = _get_folder(db, folder_id)
    folder.index_status = "indexing"
    folder.index_error = None
    db.commit()
    db.refresh(folder)
    background_tasks.add_task(reindex_reference_folder, folder.id)
    return _folder_read(db, folder)


@router.get(
    "/reference-folders/{folder_id}/texts", response_model=list[ReferenceTextListItem]
)
def list_reference_texts(folder_id: int, db: Session = Depends(get_db)):
    folder = _get_folder(db, folder_id)
    texts = db.scalars(
        select(ReferenceText)
        .where(ReferenceText.folder_id == folder.id)
        .order_by(ReferenceText.created_at, ReferenceText.id)
    ).all()
    return [_text_list_item(text) for text in texts]


@router.post(
    "/reference-folders/{folder_id}/texts",
    status_code=status.HTTP_201_CREATED,
    response_model=ReferenceTextRead,
)
def create_reference_text(
    folder_id: int, body: ReferenceTextCreate, db: Session = Depends(get_db)
):
    folder = _get_folder(db, folder_id)
    text = ReferenceText(
        folder_id=folder.id,
        title=body.title or _default_title(body.text),
        source="paste",
        text=body.text,
    )
    db.add(text)
    _apply_profile(text)
    db.commit()
    db.refresh(text)
    _index_text(db, text)
    return _text_read(text)


@router.post(
    "/reference-folders/{folder_id}/texts/upload",
    status_code=status.HTTP_201_CREATED,
    response_model=ReferenceUploadResponse,
)
def upload_reference_texts(
    folder_id: int,
    files: list[UploadFile] = File(...),
    title: str | None = Form(default=None),
    db: Session = Depends(get_db),
):
    folder = _get_folder(db, folder_id)
    clean_title = (title or "").strip() or None
    if clean_title is not None and len(files) != 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Заголовок можно задать только для одного файла",
        )
    items: list[ReferenceTextRead] = []
    errors: list[ReferenceUploadError] = []
    for file in files:
        filename = Path(file.filename or "").name or "file"
        content = file.file.read(MAX_FILE_BYTES + 1)
        try:
            value = extract_text(filename, content)
        except ReferenceParseError as exc:
            errors.append(
                ReferenceUploadError(
                    filename=filename, code=exc.code, message=exc.message
                )
            )
            continue
        text = ReferenceText(
            folder_id=folder.id,
            title=clean_title or _title_from_filename(filename),
            source="file",
            filename=filename,
            text=value,
        )
        db.add(text)
        _apply_profile(text)
        db.commit()
        db.refresh(text)
        _index_text(db, text)
        items.append(_text_read(text))
    if not items and errors:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=ReferenceUploadResponse(
                items=[], errors=errors
            ).model_dump(mode="json"),
        )
    return ReferenceUploadResponse(items=items, errors=errors)


@router.get("/reference-texts/{text_id}", response_model=ReferenceTextRead)
def get_reference_text(text_id: int, db: Session = Depends(get_db)):
    return _text_read(_get_text(db, text_id))


@router.patch("/reference-texts/{text_id}", response_model=ReferenceTextRead)
def update_reference_text(
    text_id: int, body: ReferenceTextUpdate, db: Session = Depends(get_db)
):
    text = _get_text(db, text_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("title") is not None:
        text.title = changes["title"]
    new_text = changes.get("text")
    if new_text is not None:
        text.text = new_text
        _apply_profile(text)
    db.commit()
    db.refresh(text)
    if new_text is not None:
        _index_text(db, text)
    return _text_read(text)


@router.delete("/reference-texts/{text_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reference_text(text_id: int, db: Session = Depends(get_db)):
    text = _get_text(db, text_id)
    try:
        reference_index.delete_reference(text.id)
    except reference_index.ReferenceIndexError as exc:
        logger.warning("Reference index cleanup failed: %s", exc)
    db.delete(text)
    db.commit()
