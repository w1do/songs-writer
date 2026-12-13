import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Preset(Base):
    __tablename__ = "presets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(200))
    genre: Mapped[str] = mapped_column(String(100))
    bpm_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bpm_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    energy: Mapped[float | None] = mapped_column(Float, nullable=True)
    rhyme_scheme: Mapped[str | None] = mapped_column(String(20), nullable=True)
    syllables_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    syllables_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    style_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    negative_style_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    sound_scene: Mapped[str | None] = mapped_column(Text, nullable=True)
    hooks_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    effects_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    chorus_vocal_style: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ReferenceFolder(Base):
    __tablename__ = "reference_folders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    index_status: Mapped[str] = mapped_column(
        String(20), default="idle", server_default="idle"
    )
    index_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    indexed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    texts: Mapped[list["ReferenceText"]] = relationship(
        back_populates="folder",
        cascade="all, delete-orphan",
        order_by="ReferenceText.created_at",
    )


class Song(Base):
    __tablename__ = "songs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    kind: Mapped[str] = mapped_column(
        String(20), default="draft", server_default="draft"
    )
    analysis_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    idea: Mapped[str | None] = mapped_column(Text, nullable=True)
    story: Mapped[str | None] = mapped_column(Text, nullable=True)
    lyrics: Mapped[str | None] = mapped_column(Text, nullable=True)
    track_settings: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    analysis: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    generation_settings: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    preset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("presets.id", ondelete="SET NULL"),
        nullable=True,
    )
    reference_folder_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("reference_folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    preset: Mapped[Preset | None] = relationship()
    reference_folder: Mapped[ReferenceFolder | None] = relationship()
    messages: Mapped[list["Message"]] = relationship(
        back_populates="song",
        cascade="all, delete-orphan",
        order_by="Message.created_at",
    )
    scene_steps: Mapped[list["SceneStep"]] = relationship(
        back_populates="song",
        cascade="all, delete-orphan",
        order_by="SceneStep.position",
    )

    @property
    def reference_folder_name(self) -> str | None:
        return self.reference_folder.name if self.reference_folder is not None else None


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    song_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("songs.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(50))
    content: Mapped[str] = mapped_column(Text)
    message_metadata: Mapped[dict | None] = mapped_column(
        "metadata", JSONB, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    song: Mapped[Song] = relationship(back_populates="messages")


class SceneStep(Base):
    """Шаг сцены трека: тип из фиксированного набора, описание и текст блока."""

    __tablename__ = "scene_steps"
    __table_args__ = (
        UniqueConstraint("song_id", "position", name="uq_scene_steps_song_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    song_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("songs.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(16))
    description: Mapped[str] = mapped_column(
        Text, default="", server_default=""
    )
    block_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    song: Mapped[Song] = relationship(back_populates="scene_steps")


class ReferenceText(Base):
    __tablename__ = "reference_texts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folder_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("reference_folders.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(
        String(20), default="paste", server_default="paste"
    )
    filename: Mapped[str | None] = mapped_column(String(500), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    style_profile: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    index_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending"
    )
    index_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    chunks_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    indexed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    folder: Mapped[ReferenceFolder] = relationship(back_populates="texts")


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(50))
    title: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(300), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    seed_key: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
