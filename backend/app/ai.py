import json
import uuid
from typing import Any, NamedTuple, TypeVar

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_session
from app.config import settings
from app.database import get_db
from app.models import Message, Preset, ReferenceText, Rule, Song
from app.schemas import (
    AnalyzeIdeaResult,
    ChatAIResult,
    ChorusResult,
    ContinueSectionRequest,
    ContinueSectionResult,
    DraftLyricsRequest,
    FinishSongResult,
    HookResult,
    LineActionRequest,
    LineActionResult,
    LyricsDraftResult,
    MessageRead,
    PrepareTrackResult,
    SongChatRequest,
    SongChatResponse,
    SongRead,
    StructureResult,
)
from app.services import reference_index
from app.services.ai import (
    AIServiceError,
    build_chat_context,
    build_song_context,
    build_style_context,
    log_message,
    parse_structured,
    request_completion,
)
from app.services.quality import analyze_lines, build_quality_retry_note
from app.services.reference_context import (
    build_copy_retry_note,
    build_fragments_block,
    build_reference_query,
    build_rules_block,
    extract_generated_lines,
)
from app.services.similarity import find_copied_lines

router = APIRouter(prefix="/songs", dependencies=[Depends(require_session)])

SONG_CONTEXT_NOTE = (
    "В поле song переданы все настройки песни: story, idea, title, "
    "analysis (theme, emotion, genre, bpm, energy, structure), lyrics, "
    "generation_settings целиком и track_settings целиком (style_prompt, "
    "negative_style_prompt, performance и другие ключи), а также preset целиком "
    "(name, genre, bpm_min, bpm_max, energy, style_prompt, negative_style_prompt, "
    "sound_scene, hooks_prompt, effects_prompt, chorus_vocal_style, description, "
    "rhyme_scheme, syllables_min, syllables_max), "
    "если пресет выбран. Опирайся на эти данные и не переспрашивай то, что в них "
    "уже есть. Жанр — контекст, а не жёсткое ограничение."
)

QUALITY_NOTE = (
    "Требования к тексту: слово не рифмуй с самим собой, его же формой и однокоренным; "
    "не начинай несколько строк одним и тем же словом; одну мысль не пересказывай "
    "другими словами. Окончание не подгоняй под рифму: порядок слов важнее, неточная "
    "рифма с живой фразой лучше точной. Одна конкретная сцена на куплет, вывод — в "
    "припеве. Ключевое слово проверь: если звучит в блоке чаще одного-двух раз, оставь "
    "одно место. Клише-образы не бери, если они не перевёрнуты конкретикой. "
    "Если в пресете задана схема рифмовки (rhyme_scheme) или диапазон слогов "
    "(syllables_min–syllables_max), держись их: рифмуй строки по группам схемы и "
    "укладывай строку в число слогов. Но смысл важнее: если строка ломается под "
    "схему, оставь живую фразу и скажи об этом в note."
)

ANALYZE_IDEA_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту разобрать идею песни. "
    "Ответь только JSON-объектом с полями: "
    "theme (строка), emotion (строка), genre (строка), bpm (целое 40-220), "
    "energy (число 0-1), structure (массив строк с названиями секций). "
    "Не пиши текст песни. " + SONG_CONTEXT_NOTE
)

LINE_ACTION_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту править текст песни. "
    "Действие задаётся полем action: "
    "variants, continue, rewrite, rhyme, flow, vocal. "
    "Если передан selection, предлагай варианты "
    "только для этого фрагмента строки. "
    "Ответь только JSON-объектом с полями: "
    "variants (массив от 1 до 5 строк с вариантами), note (строка или null). "
    "Не меняй текст песни сам, варианты применит пользователь. "
    + SONG_CONTEXT_NOTE
    + " "
    + QUALITY_NOTE
)

CONTINUE_SECTION_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту продолжить куплет или раздел песни. "
    "Поле section содержит уже написанный текст раздела. "
    "Ответь только JSON-объектом с полями: "
    "variants (массив от 1 до 5 вариантов продолжения, "
    "каждый вариант — несколько строк через перенос строки), "
    "note (строка или null). "
    "Не переписывай написанные строки и не меняй текст песни сам. "
    + SONG_CONTEXT_NOTE
    + " "
    + QUALITY_NOTE
)

HOOK_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту написать хук песни. "
    "Ответь только JSON-объектом с полем "
    "variants (массив от 1 до 5 строк-вариантов хука), "
    "согласованных с темой, жанром, эмоцией и текстом. "
    + SONG_CONTEXT_NOTE
    + " "
    + QUALITY_NOTE
)

CHORUS_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту написать припев песни. "
    "Ответь только JSON-объектом с полем "
    "variants (массив от 1 до 5 вариантов, каждый вариант — массив строк припева), "
    "учитывающих уже написанные куплеты, тему, жанр и эмоцию. "
    + SONG_CONTEXT_NOTE
    + " "
    + QUALITY_NOTE
)

LYRICS_DRAFT_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту придумать черновик песни. "
    "Ответь только JSON-объектом с полем variants "
    "(массив от 1 до 3 вариантов). Каждый вариант — полная песня целиком: "
    "структура из блоков в квадратных скобках на отдельной строке, например [INTRO], [VERSE], "
    "[PRE-CHORUS], [CHORUS], [BRIDGE], [OUTRO], в логичном порядке. "
    "Припев повторяется одинаково в каждом повторе. "
    "Каждый блок заполнен строками текста, пустых блоков и заголовков без текста не должно быть, "
    "между блоками одна пустая строка. Не используй другие квадратные скобки внутри текста. "
    "Учитывай тему, жанр, эмоцию и уже написанный текст песни, если он есть. "
    "Пиши разговорным языком, избегай клише и случайных рифм. "
    + SONG_CONTEXT_NOTE
    + " "
    + QUALITY_NOTE
)

STRUCTURE_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту выстроить структуру песни. "
    "Ответь только JSON-объектом с полями: "
    "sections (массив строк с названиями секций, например VERSE, CHORUS, BRIDGE), "
    "reason (строка или null). Учитывай уже написанный текст. " + SONG_CONTEXT_NOTE
)

FINISH_SONG_SYSTEM_PROMPT = (
    "Ты делаешь финальный разбор текста песни. "
    "Ответь только JSON-объектом с полем comments "
    "(массив строк с замечаниями и рекомендациями, минимум одна строка). "
    "Не переписывай текст песни. "
    + SONG_CONTEXT_NOTE
    + " "
    + QUALITY_NOTE
)

PREPARE_TRACK_SYSTEM_PROMPT = (
    "Ты готовишь данные для генерации трека по тексту песни. "
    "Ответь только JSON-объектом с полями: "
    "style_prompt (строка), negative_style_prompt (строка или null), "
    "performance (строка или null), "
    "generation_settings (объект с настройками генерации, может быть пустым). "
    + SONG_CONTEXT_NOTE
)

CHAT_SYSTEM_PROMPT = (
    "Ты помогаешь музыканту создать текст песни в режиме диалога. "
    "В поле song переданы все настройки песни: story, idea, title, "
    "analysis (theme, emotion, genre, bpm, energy, structure), lyrics, "
    "generation_settings целиком и track_settings целиком (style_prompt, "
    "negative_style_prompt, performance и другие ключи), а также preset целиком "
    "(name, genre, bpm_min, bpm_max, energy, style_prompt, negative_style_prompt, "
    "sound_scene, hooks_prompt, effects_prompt, chorus_vocal_style, description, "
    "rhyme_scheme, syllables_min, syllables_max), "
    "если пресет выбран. Поле messages — предыдущие реплики диалога, "
    "поле message — текущая просьба. "
    "Опирайся на эти данные и не переспрашивай то, что в них уже есть. "
    "Жанр — контекст, а не жёсткое ограничение. "
    "Текст строится из секций с тегами на отдельной строке: "
    "[INTRO], [VERSE], [PRE-CHORUS], [CHORUS], [BRIDGE], [OUTRO]. "
    "Хуки и припевы выстраивай через [CHORUS]. "
    "Меняй только секции, которых касается просьба, остальной текст сохраняй дословно. "
    "Если просьба неясна, задай один уточняющий вопрос в reply и верни lyrics как null. "
    "Ответь только JSON-объектом с полями: "
    "reply (строка, краткий комментарий на языке пользователя), "
    "lyrics (строка с полным обновлённым текстом или null, если текст не менялся). "
    + QUALITY_NOTE
)

CHAT_ACTION = "chat"
CHAT_HISTORY_LIMIT = 20
CHAT_ATTEMPTS = 2

REFERENCE_FOLDER_REQUIRED_MESSAGE = (
    "Выберите папку референсов или загрузите референсные тексты, чтобы продолжить."
)
REFERENCE_FOLDER_EMPTY_MESSAGE = (
    "В папке референсов нет текстов — загрузите хотя бы один"
)
REFERENCE_UNAVAILABLE_MESSAGE = "Референсы сейчас недоступны — повторите позже."
REFERENCE_NOTICE = (
    "Подходящих фрагментов в референсах не нашлось — текст написан по правилам."
)


class ReferencePromptContext(NamedTuple):
    """Промпт с правилами и референсами, найденные фрагменты и признак «фрагментов нет»."""

    prompt: str
    fragments: list[str]
    no_fragments: bool


ModelT = TypeVar("ModelT", bound=BaseModel)


def _get_song(db: Session, song_id: uuid.UUID) -> Song:
    song = db.get(Song, song_id)
    if song is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Song not found"
        )
    return song


def _require_reference_folder(db: Session, song: Song) -> int | None:
    """Проверить папку референсов до обращения к AI и записи сообщений.

    Возвращает id папки, либо None для аудио-референса (kind='reference'):
    такие песни не генерируют текст и блокировкой не затрагиваются.
    """
    if song.kind == "reference":
        return None
    if song.reference_folder_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "reference_folder_required",
                "message": REFERENCE_FOLDER_REQUIRED_MESSAGE,
            },
        )
    has_texts = db.scalar(
        select(ReferenceText.id)
        .where(ReferenceText.folder_id == song.reference_folder_id)
        .limit(1)
    )
    if has_texts is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "reference_folder_empty",
                "message": REFERENCE_FOLDER_EMPTY_MESSAGE,
            },
        )
    return song.reference_folder_id


def _active_rules(db: Session) -> list[Rule]:
    return list(
        db.scalars(
            select(Rule)
            .where(Rule.is_active.is_(True))
            .order_by(Rule.category, Rule.position, Rule.id)
        ).all()
    )


def _request_text(request_payload: dict | None) -> str | None:
    """Текущая просьба пользователя для запроса смыслового поиска."""
    if not request_payload:
        return None
    parts = [
        request_payload[key].strip()
        for key in ("line", "section")
        if isinstance(request_payload.get(key), str) and request_payload[key].strip()
    ]
    return "\n".join(parts) or None


def _system_prompt_with_context(
    db: Session,
    base_prompt: str,
    folder_id: int | None,
    query: str,
) -> ReferencePromptContext:
    """Дополнить системный промпт правилами и фрагментами референсов.

    Возвращает промпт, тексты найденных фрагментов для пост-проверки
    на копирование и признак того, что подходящих фрагментов не нашлось.
    Ошибка поиска даёт 503 без обращения к AI.
    """
    blocks: list[str] = []
    rules_block = build_rules_block(_active_rules(db))
    if rules_block:
        blocks.append(rules_block)
    fragments: list[str] = []
    no_fragments = False
    if folder_id is not None:
        try:
            chunks = reference_index.search(
                folder_id, query, top_k=settings.reference_search_top_k
            )
        except reference_index.ReferenceIndexError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "reference_unavailable",
                    "message": REFERENCE_UNAVAILABLE_MESSAGE,
                },
            ) from exc
        fragments = [chunk.text for chunk in chunks if chunk.text.strip()]
        fragments_block = build_fragments_block(chunks)
        if fragments_block:
            blocks.append(fragments_block)
        else:
            no_fragments = True
    if not blocks:
        return ReferencePromptContext(base_prompt, fragments, no_fragments)
    return ReferencePromptContext(
        f"{base_prompt}\n\n" + "\n\n".join(blocks), fragments, no_fragments
    )


@router.post("/{song_id}/analyze-idea", response_model=SongRead)
def analyze_idea(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    context = build_song_context(song, song.preset)
    prompt_context = _system_prompt_with_context(
        db, ANALYZE_IDEA_SYSTEM_PROMPT, folder_id, build_reference_query(context)
    )
    log_message(
        db, song, "user", "analyze-idea", {"action": "analyze-idea", "context": context}
    )
    try:
        content = request_completion(prompt_context.prompt, str(context))
        result = parse_structured(content, AnalyzeIdeaResult)
    except AIServiceError as exc:
        log_message(db, song, "error", str(exc), {"action": "analyze-idea"})
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    log_message(db, song, "assistant", content, {"action": "analyze-idea"})
    song.analysis = {**(song.analysis or {}), **result.model_dump()}
    db.commit()
    db.refresh(song)
    return song


def _run_ai_action(
    db: Session,
    song: Song,
    action: str,
    system_prompt: str,
    schema: type[ModelT],
    request_payload: dict | None = None,
    style_context: dict | None = None,
    *,
    folder_id: int | None = None,
    use_references: bool = True,
) -> ModelT:
    context = build_song_context(song, song.preset)
    fragments: list[str] = []
    no_fragments = False
    if use_references:
        prompt_context = _system_prompt_with_context(
            db,
            system_prompt,
            folder_id,
            build_reference_query(context, _request_text(request_payload)),
        )
        system_prompt = prompt_context.prompt
        fragments = prompt_context.fragments
        no_fragments = prompt_context.no_fragments
    prompt_payload: dict = {"song": context, "request": request_payload or {}}
    log_metadata: dict = {
        "action": action,
        "context": context,
        "request": request_payload,
    }
    if style_context is not None:
        prompt_payload["style_context"] = style_context
        log_metadata["style_context"] = style_context
    user_prompt = json.dumps(prompt_payload, ensure_ascii=False)
    log_message(db, song, "user", action, log_metadata)
    content, result = _request_structured(
        db, song, action, system_prompt, user_prompt, schema
    )
    copied = _copied_lines(result, fragments)
    issues = _quality_issues(result, song)
    if copied or issues:
        retry_prompt = f"{user_prompt}\n\n{_retry_note(copied, issues)}"
        content, result = _request_structured(
            db, song, action, system_prompt, retry_prompt, schema
        )
        remaining = _copied_lines(result, fragments)
        if remaining:
            result.reference_warnings = remaining
        remaining_issues = _quality_issues(result, song)
        if remaining_issues:
            _attach_quality_warnings(result, remaining_issues)
    _attach_reference_notice(result, no_fragments)
    log_message(db, song, "assistant", content, {"action": action})
    return result


def _attach_reference_notice(result: BaseModel, no_fragments: bool) -> None:
    """Пометить ответ, что подходящих фрагментов референсов не нашлось."""
    if not no_fragments or "reference_notice" not in type(result).model_fields:
        return
    result.reference_notice = REFERENCE_NOTICE


def _attach_quality_warnings(
    result: BaseModel, issues: list[dict[str, Any]]
) -> None:
    """Отдать замечания качества, если схема результата их поддерживает."""
    if "quality_warnings" not in type(result).model_fields:
        return
    result.quality_warnings = issues


def _retry_note(copied: list[str], issues: list[dict[str, Any]]) -> str:
    """Текст повторной попытки: копирование из референсов и качество строк."""
    notes: list[str] = []
    if copied:
        notes.append(build_copy_retry_note(copied))
    if issues:
        notes.append(build_quality_retry_note(issues))
    return "\n\n".join(notes)


def _request_structured(
    db: Session,
    song: Song,
    action: str,
    system_prompt: str,
    user_prompt: str,
    schema: type[ModelT],
) -> tuple[str, ModelT]:
    try:
        content = request_completion(system_prompt, user_prompt)
    except AIServiceError as exc:
        log_message(db, song, "error", str(exc), {"action": action})
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    try:
        return content, parse_structured(content, schema)
    except AIServiceError as exc:
        log_message(
            db, song, "error", str(exc), {"action": action, "raw_response": content}
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc


def _copied_lines(result: BaseModel, fragments: list[str]) -> list[str]:
    """Строки ответа, повторяющие найденные фрагменты референсов."""
    if not fragments:
        return []
    return find_copied_lines("\n".join(extract_generated_lines(result)), fragments)


def _generated_blocks(result: BaseModel) -> list[str]:
    """Варианты ответа отдельными блоками текста для проверки качества."""
    variants = (result.model_dump() or {}).get("variants")
    if isinstance(variants, str):
        return [variants]
    if not isinstance(variants, list):
        return []
    blocks: list[str] = []
    for variant in variants:
        if isinstance(variant, str) and variant.strip():
            blocks.append(variant)
        elif isinstance(variant, list):
            text = "\n".join(str(item) for item in variant if str(item).strip())
            if text.strip():
                blocks.append(text)
    return blocks


def _quality_options(preset: Preset | None) -> dict[str, Any]:
    """Настройки пресета для детектора: только схема и слоги, если заданы."""
    if preset is None:
        return {}
    options: dict[str, Any] = {}
    if preset.rhyme_scheme and preset.rhyme_scheme.lower() != "free":
        options["rhyme_scheme"] = preset.rhyme_scheme
    if preset.syllables_min is not None and preset.syllables_max is not None:
        options["syllables_range"] = (preset.syllables_min, preset.syllables_max)
    return options


def _analyze_quality(value: str | list[str], song: Song) -> list[dict[str, Any]]:
    return analyze_lines(value, **_quality_options(song.preset))


def _quality_issues(result: BaseModel, song: Song) -> list[dict[str, Any]]:
    return _analyze_quality(_generated_blocks(result), song)


@router.post(
    "/{song_id}/line-action",
    response_model=LineActionResult,
    response_model_exclude_unset=True,
)
def line_action(
    song_id: uuid.UUID, payload: LineActionRequest, db: Session = Depends(get_db)
):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    return _run_ai_action(
        db,
        song,
        f"line-action:{payload.action}",
        LINE_ACTION_SYSTEM_PROMPT,
        LineActionResult,
        payload.model_dump(),
        folder_id=folder_id,
    )


@router.post(
    "/{song_id}/continue-section",
    response_model=ContinueSectionResult,
    response_model_exclude_unset=True,
)
def continue_section(
    song_id: uuid.UUID, payload: ContinueSectionRequest, db: Session = Depends(get_db)
):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    return _run_ai_action(
        db,
        song,
        "continue-section",
        CONTINUE_SECTION_SYSTEM_PROMPT,
        ContinueSectionResult,
        payload.model_dump(),
        folder_id=folder_id,
    )


@router.post(
    "/{song_id}/create-hook",
    response_model=HookResult,
    response_model_exclude_unset=True,
)
def create_hook(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    return _run_ai_action(
        db,
        song,
        "create-hook",
        HOOK_SYSTEM_PROMPT,
        HookResult,
        folder_id=folder_id,
    )


@router.post(
    "/{song_id}/create-chorus",
    response_model=ChorusResult,
    response_model_exclude_unset=True,
)
def create_chorus(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    return _run_ai_action(
        db,
        song,
        "create-chorus",
        CHORUS_SYSTEM_PROMPT,
        ChorusResult,
        folder_id=folder_id,
    )


@router.post(
    "/{song_id}/draft-lyrics",
    response_model=LyricsDraftResult,
    response_model_exclude_unset=True,
)
def draft_lyrics(
    song_id: uuid.UUID,
    payload: DraftLyricsRequest | None = None,
    db: Session = Depends(get_db),
):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    if not song.analysis:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сначала проанализируйте идею",
        )
    style_context = None
    if payload is not None and payload.preset_id is not None:
        preset = db.get(Preset, payload.preset_id)
        if preset is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Preset not found"
            )
        style_context = build_style_context(preset)
    return _run_ai_action(
        db,
        song,
        "draft-lyrics",
        LYRICS_DRAFT_SYSTEM_PROMPT,
        LyricsDraftResult,
        style_context=style_context,
        folder_id=folder_id,
    )


@router.post(
    "/{song_id}/structure-suggestion",
    response_model=StructureResult,
    response_model_exclude_unset=True,
)
def structure_suggestion(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    return _run_ai_action(
        db,
        song,
        "structure-suggestion",
        STRUCTURE_SYSTEM_PROMPT,
        StructureResult,
        folder_id=folder_id,
    )


@router.post(
    "/{song_id}/finish-song",
    response_model=FinishSongResult,
    response_model_exclude_unset=True,
)
def finish_song(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    return _run_ai_action(
        db,
        song,
        "finish-song",
        FINISH_SONG_SYSTEM_PROMPT,
        FinishSongResult,
        folder_id=folder_id,
    )


@router.post("/{song_id}/prepare-track", response_model=SongRead)
def prepare_track(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    result = _run_ai_action(
        db,
        song,
        "prepare-track",
        PREPARE_TRACK_SYSTEM_PROMPT,
        PrepareTrackResult,
        use_references=False,
    )
    song.track_settings = {
        **(song.track_settings or {}),
        "style_prompt": result.style_prompt,
        "negative_style_prompt": result.negative_style_prompt,
        "performance": result.performance,
    }
    song.generation_settings = {
        **(song.generation_settings or {}),
        **result.generation_settings,
    }
    db.commit()
    db.refresh(song)
    return song


def _request_chat_result(
    system_prompt: str, user_prompt: str, fragments: list[str], song: Song
) -> tuple[str, ChatAIResult, list[str], list[dict[str, Any]]]:
    """Запрос к AI с одной повторной попыткой на невалидный JSON, копирование
    или недочёты качества текста."""
    last_error: AIServiceError | None = None
    prompt = user_prompt
    for attempt in range(CHAT_ATTEMPTS):
        content = request_completion(system_prompt, prompt)
        try:
            result = parse_structured(content, ChatAIResult)
        except AIServiceError as exc:
            last_error = exc
            continue
        copied = (
            find_copied_lines(result.lyrics, fragments)
            if result.lyrics and fragments
            else []
        )
        issues = _analyze_quality(result.lyrics, song) if result.lyrics else []
        if (copied or issues) and attempt + 1 < CHAT_ATTEMPTS:
            prompt = f"{user_prompt}\n\n{_retry_note(copied, issues)}"
            continue
        return content, result, copied, issues
    raise last_error


def _song_chat_messages_stmt(song: Song):
    """Реплики чата песни без служебных записей других AI-действий.

    Другие действия журналируются как user = имя действия и assistant = сырой
    JSON ответа; в чат они не попадают.
    """
    return select(Message).where(
        Message.song_id == song.id,
        Message.role.in_(("user", "assistant")),
        Message.message_metadata["action"].astext == CHAT_ACTION,
    )


@router.get("/{song_id}/messages", response_model=list[MessageRead])
def list_chat_messages(song_id: uuid.UUID, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    return db.scalars(_song_chat_messages_stmt(song).order_by(Message.created_at)).all()


def _chat_history(db: Session, song: Song) -> list[Message]:
    """Последние реплики диалога для промпта."""
    return list(
        reversed(
            db.scalars(
                _song_chat_messages_stmt(song)
                .order_by(Message.created_at.desc())
                .limit(CHAT_HISTORY_LIMIT)
            ).all()
        )
    )


@router.post(
    "/{song_id}/chat",
    response_model=SongChatResponse,
    response_model_exclude_unset=True,
)
def chat(song_id: uuid.UUID, payload: SongChatRequest, db: Session = Depends(get_db)):
    song = _get_song(db, song_id)
    folder_id = _require_reference_folder(db, song)
    history = _chat_history(db, song)
    context = build_chat_context(song, song.preset, history)
    prompt_context = _system_prompt_with_context(
        db,
        CHAT_SYSTEM_PROMPT,
        folder_id,
        build_reference_query(context, payload.message),
    )
    system_prompt = prompt_context.prompt
    fragments = prompt_context.fragments
    user_message = log_message(
        db, song, "user", payload.message, {"action": CHAT_ACTION}
    )
    user_prompt = json.dumps(
        {"song": context, "message": payload.message}, ensure_ascii=False
    )
    try:
        content, result, warnings, issues = _request_chat_result(
            system_prompt, user_prompt, fragments, song
        )
    except AIServiceError as exc:
        log_message(db, song, "error", str(exc), {"action": CHAT_ACTION})
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    assistant_message = log_message(
        db,
        song,
        "assistant",
        result.reply,
        {"action": CHAT_ACTION, "raw_response": content},
        commit=False,
    )
    lyrics = (result.lyrics or "").strip()
    if lyrics:
        song.lyrics = lyrics
    db.commit()
    db.refresh(song)
    db.refresh(user_message)
    db.refresh(assistant_message)
    response = SongChatResponse(
        reply=result.reply,
        lyrics=song.lyrics,
        messages=[user_message, assistant_message],
    )
    if warnings:
        response.reference_warnings = warnings
    if issues:
        response.quality_warnings = issues
    if prompt_context.no_fragments:
        response.reference_notice = REFERENCE_NOTICE
    return response
