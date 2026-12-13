"""сцена трека: шаги сцены перед генерацией текста

Revision ID: 0007_track_scene_steps
Revises: 0006_reference_style_profile
Create Date: 2026-12-12

Сцена — упорядоченный список шагов с фиксированным типом и описанием.
Таблица создаётся только если её ещё нет: базы, поднятые через create_all,
получают тот же набор колонок без ошибок. Песни без шагов продолжают
работать как раньше — сцена для них пустая.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_track_scene_steps"
down_revision: str | None = "0006_reference_style_profile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("scene_steps"):
        return
    op.create_table(
        "scene_steps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "song_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("songs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column(
            "description", sa.Text(), server_default="", nullable=False
        ),
        sa.Column("block_text", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "song_id", "position", name="uq_scene_steps_song_position"
        ),
    )
    op.create_index(
        "ix_scene_steps_song_id", "scene_steps", ["song_id"]
    )


def downgrade() -> None:
    if _has_table("scene_steps"):
        op.drop_table("scene_steps")
