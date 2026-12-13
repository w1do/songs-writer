"""профиль рифмовки и манеры референсного текста

Revision ID: 0006_reference_style_profile
Revises: 0005_preset_rhyme_syllables
Create Date: 2026-12-12

Компактный профиль референса (секции, слоги, рифмы, частые слова) считается
без LLM и хранится в JSONB рядом с текстом. Колонка nullable: существующие
референсы ничего не теряют, профиль для них достраивается при первом
обращении.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_reference_style_profile"
down_revision: str | None = "0005_preset_rhyme_syllables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE reference_texts ADD COLUMN IF NOT EXISTS style_profile JSONB"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE reference_texts DROP COLUMN IF EXISTS style_profile")
