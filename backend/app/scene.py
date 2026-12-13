"""Сцена трека: шаги перед генерацией и поблочная генерация текста.

Сцена — упорядоченный список шагов из фиксированного набора типов с описанием.
Текст пишется поблочно в порядке сцены: каждый блок получает уже написанные
предыдущие блоки и всю сцену, поэтому история трека остаётся цельной.
"""

import json
import logging
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ai as ai_module
from app.auth import require_session
from app.config import settings
from app.database import get_db
from app.models import SceneStep, Song
from app.schemas import (
    ImproveStepIn,
    ImproveStepOut,
    ImproveStepResult,
    SceneBlockResult,
    SceneGenerateIn,
    SceneGenerateOut,
    ScenePut,
    SceneRead,
    SceneRegenerateOut,
    SceneStepBrief,
    SceneStepRead,
)
from app.services.ai import (
    AIServiceError,
    build_song_context,
    log_message,
    parse_structured,
)
from app.services.quality import build_quality_retry_note
from app.services.reference_context import (
    build_copy_retry_note,
    build_reference_query,
)

router = APIRouter(prefix="/songs", dependencies=[Depends(require_session)])

logger = logging.getLogger("app.scene")

SCENE_REQUIRED_MESSAGE = (
    "Сцена трека не заполнена — добавьте шаги, чтобы сгенерировать текст."
)
SCENE_INCOMPLETE_MESSAGE = (
    "Заполните описания всех шагов сцены, чтобы сгенерировать текст."
)
ANALYSIS_REQUIRED_MESSAGE = "Сначала проанализируйте идею"

ACTION_GENERATE = "scene-generate"
ACTION_REGENERATE = "scene-regenerate"
ACTION_IMPROVE = "scene-improve"

# Строка-тег Suno в ответе ИИ: тег ставит сервер, из текста блока он вырезается.
BLOCK_TAG_RE = re.compile(r"^\[[^\[\]]*\]$")

EMPTY_BLOCK_MESSAGE = "AI returned an empty block"
EMPTY_DESCRIPTION_MESSAGE = "AI response does not match expected schema"

SCENE_BLOCK_SYSTEM_PROMPT = (
    "Ты пишешь текст песни поблочно по сцене трека. "
    "Поле scene — вся сцена: шаги в порядке звучания с номером, типом и описанием. "
    "Поле step — текущий шаг: напиши текст ровно одного блока этого типа. "
    "Поле previous_blocks — уже написанные блоки по порядку: продолжай сквозную "
    "историю, не пересказывай уже сказанное и не повторяй формулировки. "
    "Поле next_blocks приходит при перегенерации: свяжи блок с тем, что идёт после. "
    "Пиши только строки текста одного блока без тегов в квадратных скобках: "
    "тег вида [Verse] ставится отдельно. "
    "Для повторного Chorus или Hook сохраняй главный образ и ключевые строки, "
    "варьируя минимально. "
    "Ответь только JSON-объектом с полем text (строка с текстом блока без тега). "
    + ai_module.SONG_CONTEXT_NOTE
    + " "
    + ai_module.QUALITY_NOTE
)

SCENE_IMPROVE_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту улучшить описание шага сцены будущего трека. "
    "Поле description — описание одного шага на языке оригинала. "
    "Исправь ошибки, опечатки и неудачные формулировки, сохрани смысл и авторский "
    "замысел. Не добавляй новых событий и деталей, не пиши текст песни. "
    "Ответь только JSON-объектом с полем description (строка) — улучшенное описание "
    "на языке оригинала, без пояснений."
)


def _scene_steps(db: Session, song: Song) -> list[SceneStep]:
    return list(
        db.scalars(
            select(SceneStep)
            .where(SceneStep.song_id == song.id)
            .order_by(SceneStep.position)
        ).all()
    )


def _incomplete_steps(steps: list[SceneStep]) -> list[SceneStepBrief]:
    return [
        SceneStepBrief(id=step.id, position=step.position, type=step.type)
        for step in steps
        if not (step.description or "").strip()
    ]


def _scene_payload(song: Song, steps: list[SceneStep]) -> SceneRead:
    incomplete = _incomplete_steps(steps)
    return SceneRead(
        song_id=song.id,
        required=settings.track_scene_required,
        steps=[SceneStepRead.model_validate(step) for step in steps],
        is_complete=bool(steps) and not incomplete,
        incomplete_steps=incomplete,
        has_blocks=any((step.block_text or "").strip() for step in steps),
    )


def require_complete_scene(db: Session, song: Song) -> list[SceneStep]:
    """Гейт полноты сцены: 409, если сцены нет или описание шага пустое.

    Используется генерацией сцены и старым draft-lyrics, когда включён флаг
    settings.track_scene_required.
    """
    steps = _scene_steps(db, song)
    if not steps:
        logger.info("scene_generation_blocked code=scene_required song_id=%s", song.id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "scene_required",
                "message": SCENE_REQUIRED_MESSAGE,
                "incomplete_steps": [],
            },
        )
    incomplete = _incomplete_steps(steps)
    if incomplete:
        logger.info(
            "scene_generation_blocked code=scene_incomplete song_id=%s", song.id
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "scene_incomplete",
                "message": SCENE_INCOMPLETE_MESSAGE,
                "incomplete_steps": [
                    step.model_dump() for step in incomplete
                ],
            },
        )
    return steps


def _strip_block_tags(text: str) -> str:
    """Убрать из ответа ИИ строки-теги вида [Verse]: тег ставит сервер."""
    lines = [
        line for line in text.splitlines() if not BLOCK_TAG_RE.match(line.strip())
    ]
    return "\n".join(lines).strip()


def _build_lyrics(steps: list[SceneStep]) -> str:
    """Текст песни из блоков: [Type] с пустой строкой между блоками."""
    blocks = [
        f"[{step.type}]\n{step.block_text.strip()}"
        for step in steps
        if (step.block_text or "").strip()
    ]
    return "\n\n".join(blocks)


def _block_query_text(step: SceneStep, previous: list[SceneStep]) -> str:
    """Запрос смыслового поиска: описание шага и конец предыдущего блока."""
    parts = [step.description.strip()]
    if previous and (previous[-1].block_text or "").strip():
        parts.append(previous[-1].block_text.strip())
    return "\n".join(part for part in parts if part)


def _block_payload(
    steps: list[SceneStep],
    step: SceneStep,
    previous: list[SceneStep],
    following: list[SceneStep],
    regenerate: bool,
) -> dict:
    """Тело запроса: сцена, текущий шаг, написанные блоки и инструкция."""
    payload: dict = {
        "scene": [
            {
                "position": item.position,
                "type": item.type,
                "description": item.description.strip(),
            }
            for item in steps
        ],
        "step": {
            "position": step.position,
            "type": step.type,
            "description": step.description.strip(),
        },
        "previous_blocks": [
            {"type": item.type, "text": item.block_text.strip()}
            for item in previous
            if (item.block_text or "").strip()
        ],
    }
    if regenerate:
        payload["next_blocks"] = [
            {"type": item.type, "text": item.block_text.strip()}
            for item in following
            if (item.block_text or "").strip()
        ]
        payload["instruction"] = (
            f"Перепиши только текст одного блока {step.type} без тегов в квадратных "
            "скобках, учитывая предыдущие и следующие блоки; сохрани место блока "
            "в истории трека."
        )
    else:
        payload["instruction"] = (
            f"Напиши только текст одного блока {step.type} без тегов в квадратных "
            "скобках. Продолжай историю трека, не пересказывай уже написанное и "
            "не повторяй формулировки."
        )
    return payload


def _request_block_text(
    db: Session,
    song: Song,
    folder_id: int | None,
    steps: list[SceneStep],
    step: SceneStep,
    *,
    previous: list[SceneStep],
    following: list[SceneStep] | None = None,
    regenerate: bool = False,
) -> str:
    """Текст одного блока: промпт с референсами и правилами плюс одна повторная
    попытка, если в тексте нашлись копии референсов или недочёты качества."""
    context = build_song_context(song, song.preset)
    prompt_context = ai_module._system_prompt_with_context(
        db,
        SCENE_BLOCK_SYSTEM_PROMPT,
        folder_id,
        build_reference_query(context, _block_query_text(step, previous)),
    )
    payload = {
        "song": context,
        **_block_payload(steps, step, previous, following or [], regenerate),
    }
    user_prompt = json.dumps(payload, ensure_ascii=False)
    content = ai_module.request_completion(prompt_context.prompt, user_prompt)
    text = _strip_block_tags(parse_structured(content, SceneBlockResult).text)
    if not text:
        raise AIServiceError(EMPTY_BLOCK_MESSAGE)
    copied = ai_module._copied_text(text, prompt_context.reference_texts)
    issues = ai_module._analyze_quality(text, song, prompt_context.banned_terms)
    if not copied and not issues:
        return text
    notes: list[str] = []
    if copied:
        notes.append(build_copy_retry_note(copied))
    if issues:
        notes.append(build_quality_retry_note(issues))
    try:
        content = ai_module.request_completion(
            prompt_context.prompt, f"{user_prompt}\n\n" + "\n\n".join(notes)
        )
        retry_text = _strip_block_tags(
            parse_structured(content, SceneBlockResult).text
        )
        return retry_text or text
    except AIServiceError:
        logger.warning(
            "scene_generation_retry_failed song_id=%s step_id=%s", song.id, step.id
        )
        return text


def _log_request(
    db: Session, song: Song, action: str, step_id: int | None = None
) -> None:
    metadata: dict = {"action": action}
    if step_id is not None:
        metadata["step_id"] = step_id
    log_message(db, song, "user", action, metadata, commit=False)


def _log_assistant(
    db: Session, song: Song, action: str, text: str, step_id: int | None = None
) -> None:
    metadata: dict = {"action": action}
    if step_id is not None:
        metadata["step_id"] = step_id
    log_message(db, song, "assistant", text, metadata, commit=False)


def _log_error(
    db: Session, song: Song, action: str, error: str, step_id: int | None = None
) -> None:
    metadata: dict = {"action": action}
    if step_id is not None:
        metadata["step_id"] = step_id
    log_message(db, song, "error", error, metadata)


@router.get("/{song_id}/scene", response_model=SceneRead)
def get_scene(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = ai_module._get_song(db, song_id)
    return _scene_payload(song, _scene_steps(db, song))


@router.put("/{song_id}/scene", response_model=SceneRead)
def put_scene(
    song_id: uuid.UUID, payload: ScenePut, db: Session = Depends(get_db)
):
    """Заменить сцену целиком: порядок массива — это position 0..n-1.

    Шаг с существующим id песни сохраняет block_text, если тип не изменился;
    при смене типа текст блока обнуляется, неизвестный id считается новым шагом.
    Позиции сначала уходят в отрицательные значения, иначе уникальность
    (song_id, position) ломается на перестановке шагов.
    songs.lyrics не пересобирается и не очищается: lyrics — авторский текст,
    сцена его не затирает.
    """
    song = ai_module._get_song(db, song_id)
    steps = _scene_steps(db, song)
    existing = {step.id: step for step in steps}
    for step in steps:
        step.position = -step.id
    db.flush()
    kept: set[int] = set()
    for position, item in enumerate(payload.steps):
        step = existing.get(item.id) if item.id is not None else None
        if step is not None and step.id not in kept:
            if step.type != item.type:
                step.block_text = None
            step.type = item.type
            step.description = item.description
            step.position = position
            kept.add(step.id)
            continue
        db.add(
            SceneStep(
                song_id=song.id,
                position=position,
                type=item.type,
                description=item.description,
            )
        )
    for step in steps:
        if step.id not in kept:
            db.delete(step)
    db.commit()
    return _scene_payload(song, _scene_steps(db, song))


@router.post("/{song_id}/scene/improve-step", response_model=ImproveStepOut)
def improve_step(
    song_id: uuid.UUID, payload: ImproveStepIn, db: Session = Depends(get_db)
):
    """Улучшить описание шага: на вход только текст, структура сцены не участвует."""
    song = ai_module._get_song(db, song_id)
    _log_request(db, song, ACTION_IMPROVE)
    try:
        content = ai_module.request_completion(
            SCENE_IMPROVE_SYSTEM_PROMPT, payload.description
        )
        result = parse_structured(content, ImproveStepResult)
    except AIServiceError as exc:
        logger.warning("scene_improve_failed song_id=%s", song.id)
        _log_error(db, song, ACTION_IMPROVE, str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    description = result.description.strip()
    if not description:
        logger.warning("scene_improve_failed song_id=%s", song.id)
        _log_error(db, song, ACTION_IMPROVE, EMPTY_DESCRIPTION_MESSAGE)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=EMPTY_DESCRIPTION_MESSAGE,
        )
    _log_assistant(db, song, ACTION_IMPROVE, description)
    db.commit()
    return ImproveStepOut(description=description)


@router.post("/{song_id}/scene/generate", response_model=SceneGenerateOut)
def generate_scene(
    song_id: uuid.UUID,
    payload: SceneGenerateIn | None = None,
    db: Session = Depends(get_db),
):
    """Сгенерировать текст поблочно в порядке сцены.

    mode="all" сначала обнуляет block_text всех шагов, mode="resume" пишет
    только шаги без текста. После каждого успешного блока текст сохраняется и
    songs.lyrics пересобирается; сбой ИИ останавливает цикл, готовые блоки
    остаются в БД.
    songs.lyrics при сбое первого блока не очищается: lyrics — авторский текст,
    генерация его не затирает.
    """
    song = ai_module._get_song(db, song_id)
    steps = require_complete_scene(db, song)
    folder_id = ai_module._require_reference_folder(db, song)
    if not song.analysis:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=ANALYSIS_REQUIRED_MESSAGE
        )
    mode = payload.mode if payload is not None else "all"
    if mode == "all":
        for step in steps:
            step.block_text = None
        db.commit()
    generated: list[int] = []
    failed_step_id: int | None = None
    error: str | None = None
    for step in steps:
        if mode == "resume" and (step.block_text or "").strip():
            continue
        previous = [
            item
            for item in steps
            if item.position < step.position and (item.block_text or "").strip()
        ]
        _log_request(db, song, ACTION_GENERATE, step.id)
        try:
            text = _request_block_text(
                db, song, folder_id, steps, step, previous=previous
            )
        except AIServiceError as exc:
            logger.warning(
                "scene_generation_failed song_id=%s step_id=%s", song.id, step.id
            )
            _log_error(db, song, ACTION_GENERATE, str(exc), step.id)
            failed_step_id = step.id
            error = str(exc)
            break
        step.block_text = text
        song.lyrics = _build_lyrics(steps)
        _log_assistant(db, song, ACTION_GENERATE, text, step.id)
        db.commit()
        generated.append(step.id)
    return SceneGenerateOut(
        scene=_scene_payload(song, steps),
        lyrics=song.lyrics or "",
        generated_step_ids=generated,
        failed_step_id=failed_step_id,
        error=error,
    )


@router.post(
    "/{song_id}/scene/steps/{step_id}/regenerate", response_model=SceneRegenerateOut
)
def regenerate_step(
    song_id: uuid.UUID, step_id: int, db: Session = Depends(get_db)
):
    """Перегенерировать один блок с учётом предыдущих и следующих блоков."""
    song = ai_module._get_song(db, song_id)
    steps = require_complete_scene(db, song)
    step = next((item for item in steps if item.id == step_id), None)
    if step is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Scene step not found"
        )
    folder_id = ai_module._require_reference_folder(db, song)
    if not song.analysis:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=ANALYSIS_REQUIRED_MESSAGE
        )
    previous = [
        item
        for item in steps
        if item.position < step.position and (item.block_text or "").strip()
    ]
    following = [
        item
        for item in steps
        if item.position > step.position and (item.block_text or "").strip()
    ]
    _log_request(db, song, ACTION_REGENERATE, step.id)
    try:
        text = _request_block_text(
            db,
            song,
            folder_id,
            steps,
            step,
            previous=previous,
            following=following,
            regenerate=True,
        )
    except AIServiceError as exc:
        logger.warning(
            "scene_generation_failed song_id=%s step_id=%s", song.id, step.id
        )
        _log_error(db, song, ACTION_REGENERATE, str(exc), step.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    step.block_text = text
    song.lyrics = _build_lyrics(steps)
    _log_assistant(db, song, ACTION_REGENERATE, text, step.id)
    db.commit()
    return SceneRegenerateOut(
        scene=_scene_payload(song, _scene_steps(db, song)),
        lyrics=song.lyrics or "",
    )
