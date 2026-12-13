import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def check_bpm_range(bpm_min: int | None, bpm_max: int | None) -> None:
    if bpm_min is not None and bpm_max is not None and bpm_min > bpm_max:
        raise ValueError("bpm_min must be less than or equal to bpm_max")


RHYME_SCHEMES: tuple[str, ...] = ("free", "AABB", "ABAB", "ABCB", "ABBA")


def check_rhyme_scheme(value: str | None) -> str | None:
    """Схема рифмовки из допустимого набора; пустая строка — как не задана."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if value.lower() == "free":
        return "free"
    scheme = value.upper()
    if scheme not in RHYME_SCHEMES:
        raise ValueError(
            "Схема рифмовки должна быть одной из: " + ", ".join(RHYME_SCHEMES)
        )
    return scheme


def check_syllables_range(
    syllables_min: int | None, syllables_max: int | None
) -> None:
    """Слоги положительные, минимум не больше максимума."""
    for value in (syllables_min, syllables_max):
        if value is not None and value <= 0:
            raise ValueError("Количество слогов должно быть больше нуля")
    if (
        syllables_min is not None
        and syllables_max is not None
        and syllables_min > syllables_max
    ):
        raise ValueError("Минимум слогов не может быть больше максимума")


def check_syllables_pair(
    syllables_min: int | None, syllables_max: int | None
) -> None:
    """Диапазон слогов задаётся парой: одно поле без второго не работает."""
    if (syllables_min is None) != (syllables_max is None):
        raise ValueError(
            "Укажите и минимум, и максимум слогов или оставьте оба поля пустыми"
        )


STYLE_TEXT_LIMIT = 1000
NEGATIVE_STYLE_LIMIT = 1000

BANNED_WORDS_CATEGORY = "banned_words"

RULE_CATEGORIES: dict[str, str] = {
    "forbidden_verbs": "Запрещённые и лишние глаголы",
    "forbidden_words": "Запрещённые и лишние слова",
    "rhyme": "Рифма",
    "line_length": "Длина строк",
    "structure": "Структура куплета и припева",
    "style": "Стиль",
    BANNED_WORDS_CATEGORY: "Запрещённые слова (жёсткий список)",
}
RuleCategory = Literal[
    "forbidden_verbs",
    "forbidden_words",
    "rhyme",
    "line_length",
    "structure",
    "style",
    "banned_words",
]

_STYLE_PARTS = (
    ("genre", "Genre"),
    ("bpm", "BPM"),
    ("energy", "Energy"),
    ("style_prompt", "Style"),
    ("sound_scene", "Sound scene"),
    ("hooks_prompt", "Hooks"),
    ("effects_prompt", "Effects"),
    ("chorus_vocal_style", "Chorus vocal style"),
    ("description", "Description"),
)
_TRIM_ORDER = (
    "description",
    "chorus_vocal_style",
    "effects_prompt",
    "hooks_prompt",
    "sound_scene",
    "style_prompt",
)


def _style_length(data: dict[str, Any]) -> int:
    bpm_min, bpm_max = data.get("bpm_min"), data.get("bpm_max")
    bpm = ""
    if bpm_min is not None and bpm_max is not None:
        bpm = f"{bpm_min}-{bpm_max}"
    elif bpm_min is not None or bpm_max is not None:
        bpm = str(bpm_min if bpm_min is not None else bpm_max)
    lines = []
    for key, label in _STYLE_PARTS:
        value = bpm if key == "bpm" else data.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            lines.append(f"{label}: {text}")
    return len("\n".join(lines))


def fit_preset_limits(data: Any) -> Any:
    """Trim preset text fields so copied style and negative are <= 1000 chars each."""
    if not isinstance(data, dict):
        return data
    data = dict(data)
    negative = data.get("negative_style_prompt")
    if isinstance(negative, str) and len(negative.strip()) > NEGATIVE_STYLE_LIMIT:
        data["negative_style_prompt"] = negative.strip()[:NEGATIVE_STYLE_LIMIT].rstrip()
    for key in _TRIM_ORDER:
        excess = _style_length(data) - STYLE_TEXT_LIMIT
        if excess <= 0:
            break
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        value = value.strip()
        data[key] = value[: max(0, len(value) - excess)].rstrip() or None
    return data


class SongCreate(BaseModel):
    idea: str = Field(min_length=1)
    title: str | None = Field(default=None, max_length=300)
    preset_id: uuid.UUID | None = None
    reference_folder_id: int = Field(ge=1)


class SongUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    idea: str | None = Field(default=None, min_length=1)
    story: str | None = Field(default=None, max_length=10000)
    lyrics: str | None = None
    track_settings: dict[str, Any] | None = None
    analysis: dict[str, Any] | None = None
    generation_settings: dict[str, Any] | None = None
    preset_id: uuid.UUID | None = None
    reference_folder_id: int | None = Field(default=None, ge=1)


class SongRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str | None
    idea: str | None
    story: str | None
    lyrics: str | None
    track_settings: dict[str, Any] | None
    analysis: dict[str, Any] | None
    generation_settings: dict[str, Any] | None
    preset_id: uuid.UUID | None
    reference_folder_id: int | None
    reference_folder_name: str | None = None
    kind: str
    analysis_status: str | None
    created_at: datetime
    updated_at: datetime


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class SongChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        return value


class ChatAIResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reply: str = Field(min_length=1)
    lyrics: str | None = None


class SongChatResponse(BaseModel):
    reply: str
    lyrics: str | None
    messages: list[MessageRead]
    reference_warnings: list[str] | None = None
    reference_notice: str | None = None
    quality_warnings: list[dict[str, Any]] = Field(default_factory=list)


class SongListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str | None
    idea: str | None
    preset_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class SongReferenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str | None
    kind: str
    analysis_status: str | None


class SongExport(BaseModel):
    song_id: uuid.UUID
    title: str | None
    lyrics: str | None
    style_prompt: str | None
    negative_style_prompt: str | None
    performance: str | None
    generation_settings: dict[str, Any] | None


class PresetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    genre: str = Field(min_length=1, max_length=100)
    bpm_min: int | None = None
    bpm_max: int | None = None
    energy: float | None = None
    rhyme_scheme: str | None = None
    syllables_min: int | None = None
    syllables_max: int | None = None
    style_prompt: str | None = None
    negative_style_prompt: str | None = None
    sound_scene: str | None = None
    hooks_prompt: str | None = None
    effects_prompt: str | None = None
    chorus_vocal_style: str | None = None
    description: str | None = None

    @model_validator(mode="before")
    @classmethod
    def fit_limits(cls, data: Any) -> Any:
        return fit_preset_limits(data)

    @field_validator("rhyme_scheme")
    @classmethod
    def validate_rhyme_scheme(cls, value: str | None) -> str | None:
        return check_rhyme_scheme(value)

    @model_validator(mode="after")
    def validate_bpm(self) -> "PresetCreate":
        check_bpm_range(self.bpm_min, self.bpm_max)
        check_syllables_pair(self.syllables_min, self.syllables_max)
        check_syllables_range(self.syllables_min, self.syllables_max)
        return self


class PresetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    genre: str | None = Field(default=None, min_length=1, max_length=100)
    bpm_min: int | None = None
    bpm_max: int | None = None
    energy: float | None = None
    rhyme_scheme: str | None = None
    syllables_min: int | None = None
    syllables_max: int | None = None
    style_prompt: str | None = None
    negative_style_prompt: str | None = None
    sound_scene: str | None = None
    hooks_prompt: str | None = None
    effects_prompt: str | None = None
    chorus_vocal_style: str | None = None
    description: str | None = None

    @model_validator(mode="before")
    @classmethod
    def fit_limits(cls, data: Any) -> Any:
        return fit_preset_limits(data)

    @field_validator("rhyme_scheme")
    @classmethod
    def validate_rhyme_scheme(cls, value: str | None) -> str | None:
        return check_rhyme_scheme(value)

    @model_validator(mode="after")
    def validate_bpm(self) -> "PresetUpdate":
        check_bpm_range(self.bpm_min, self.bpm_max)
        check_syllables_range(self.syllables_min, self.syllables_max)
        return self


class PresetGenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1000)


class PresetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    genre: str
    bpm_min: int | None
    bpm_max: int | None
    energy: float | None
    rhyme_scheme: str | None
    syllables_min: int | None
    syllables_max: int | None
    style_prompt: str | None
    negative_style_prompt: str | None
    sound_scene: str | None
    hooks_prompt: str | None
    effects_prompt: str | None
    chorus_vocal_style: str | None
    description: str | None
    created_at: datetime
    updated_at: datetime


class AnalyzeIdeaResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: str = Field(min_length=1)
    emotion: str = Field(min_length=1)
    genre: str = Field(min_length=1)
    bpm: int = Field(ge=40, le=220)
    energy: float = Field(ge=0, le=1)
    structure: list[str] = Field(min_length=1)


class ReferenceAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: str
    emotions: list[str]
    genre_context: list[str]
    bpm: int | None
    energy: str
    structure: list[str]
    delivery: str
    rhyme_and_flow: str
    transcript: str


class LineActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["variants", "continue", "rewrite", "rhyme", "flow", "vocal"]
    line: str = Field(min_length=1)
    selection: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_selection(self) -> "LineActionRequest":
        if self.selection is not None and self.selection not in self.line:
            raise ValueError("selection must be a part of line")
        return self


class LineActionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variants: list[str] = Field(min_length=1, max_length=5)
    note: str | None = None
    reference_warnings: list[str] | None = None
    reference_notice: str | None = None
    quality_warnings: list[dict[str, Any]] = Field(default_factory=list)


class ContinueSectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section: str = Field(min_length=1)


class ContinueSectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variants: list[str] = Field(min_length=1, max_length=5)
    note: str | None = None
    reference_warnings: list[str] | None = None
    reference_notice: str | None = None
    quality_warnings: list[dict[str, Any]] = Field(default_factory=list)


class HookResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variants: list[str] = Field(min_length=1, max_length=5)
    reference_warnings: list[str] | None = None
    reference_notice: str | None = None


class ChorusResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variants: list[list[str]] = Field(min_length=1, max_length=5)
    reference_warnings: list[str] | None = None
    reference_notice: str | None = None


class DraftLyricsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset_id: uuid.UUID | None = None


class LyricsDraftResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    variants: list[str] = Field(min_length=1)
    reference_warnings: list[str] | None = None
    reference_notice: str | None = None
    quality_warnings: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("variants", mode="before")
    @classmethod
    def join_line_lists(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [
                "\n".join(str(line) for line in item) if isinstance(item, list) else item
                for item in value
            ]
        return value

    @field_validator("variants")
    @classmethod
    def normalize_variants(cls, value: list[str]) -> list[str]:
        variants = [item.strip() for item in value if item.strip()][:3]
        if not variants:
            raise ValueError("variants must contain non-empty text")
        return variants


class StructureResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sections: list[str] = Field(min_length=1)
    reason: str | None = None


class FinishSongResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comments: list[str] = Field(min_length=1)


class PrepareTrackResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style_prompt: str = Field(min_length=1)
    negative_style_prompt: str | None = None
    performance: str | None = None
    generation_settings: dict[str, Any] = Field(default_factory=dict)


MAX_SCENE_STEPS = 30
SCENE_STEP_DESCRIPTION_LIMIT = 2000
SCENE_STEP_TYPES: tuple[str, ...] = (
    "Intro",
    "Verse",
    "Hook",
    "Chorus",
    "Bridge",
    "Outro",
)
SceneStepType = Literal["Intro", "Verse", "Hook", "Chorus", "Bridge", "Outro"]


class SceneStepInput(BaseModel):
    """Шаг сцены при замене сцены целиком: id существующего шага или новый."""

    model_config = ConfigDict(extra="forbid")

    id: int | None = Field(default=None, ge=1)
    type: SceneStepType
    description: str = Field(default="", max_length=SCENE_STEP_DESCRIPTION_LIMIT)

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str) -> str:
        return value.strip()


class ScenePut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[SceneStepInput] = Field(
        default_factory=list, max_length=MAX_SCENE_STEPS
    )


class SceneStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    type: str
    description: str
    block_text: str | None


class SceneStepBrief(BaseModel):
    """Незаполненный шаг сцены: без описания и текста блока."""

    id: int
    position: int
    type: str


class SceneRead(BaseModel):
    song_id: uuid.UUID
    required: bool
    steps: list[SceneStepRead]
    is_complete: bool
    incomplete_steps: list[SceneStepBrief]
    has_blocks: bool


class ImproveStepIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=SCENE_STEP_DESCRIPTION_LIMIT)

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Описание шага не может быть пустым")
        return value


class ImproveStepResult(BaseModel):
    """Ответ ИИ на улучшение описания шага."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1)


class ImproveStepOut(BaseModel):
    description: str


class SceneGenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["all", "resume"] = "all"


class SceneGenerateOut(BaseModel):
    scene: SceneRead
    lyrics: str
    generated_step_ids: list[int] = Field(default_factory=list)
    failed_step_id: int | None = None
    error: str | None = None


class SceneRegenerateOut(BaseModel):
    scene: SceneRead
    lyrics: str


class SceneBlockResult(BaseModel):
    """Ответ ИИ на генерацию одного блока: текст без тега Suno."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)


class ReferenceFolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


class ReferenceFolderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


class ReferenceFolderRead(BaseModel):
    id: int
    name: str
    texts_count: int
    songs_count: int
    index_status: str
    index_error: str | None
    indexed_at: datetime | None
    created_at: datetime


class ReferenceTextCreate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    text: str = Field(min_length=1, max_length=200_000)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value


class ReferenceTextUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    text: str | None = Field(default=None, min_length=1, max_length=200_000)

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value


class ReferenceTextListItem(BaseModel):
    id: int
    folder_id: int
    title: str
    source: str
    filename: str | None
    preview: str
    chars_count: int
    index_status: str
    index_error: str | None
    chunks_count: int
    created_at: datetime
    updated_at: datetime


class ReferenceTextRead(ReferenceTextListItem):
    text: str
    style_profile: dict[str, Any] | None = None


class ReferenceUploadError(BaseModel):
    filename: str
    code: str
    message: str


class ReferenceUploadResponse(BaseModel):
    items: list[ReferenceTextRead]
    errors: list[ReferenceUploadError]


class RuleCreate(BaseModel):
    category: RuleCategory
    title: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1)
    source: str | None = Field(default=None, max_length=300)
    is_active: bool = True
    is_default: bool = False
    position: int = 0

    @field_validator("title", "text")
    @classmethod
    def strip_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("field must not be blank")
        return value

    @field_validator("source")
    @classmethod
    def normalize_source(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class RuleUpdate(BaseModel):
    category: RuleCategory | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    text: str | None = Field(default=None, min_length=1)
    source: str | None = Field(default=None, max_length=300)
    is_active: bool | None = None
    is_default: bool | None = None
    position: int | None = None

    @field_validator("title", "text")
    @classmethod
    def strip_required(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("field must not be blank")
        return value

    @field_validator("source")
    @classmethod
    def normalize_source(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class RuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    title: str
    text: str
    source: str | None
    is_active: bool
    is_default: bool
    position: int


class RuleCategoryRead(BaseModel):
    key: str
    label: str
