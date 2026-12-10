"""схема рифмовки и диапазон слогов в пресете

Revision ID: 0005_preset_rhyme_syllables
Revises: 0004_quality_rules
Create Date: 2026-12-09

Пользователь настраивает пресет под ритм и рифму: схема рифмовки ("AABB",
"ABAB", "free") и диапазон слогов в строке. Поля nullable: существующие
пресеты не меняются, проверки качества включаются только для заданных
настроек.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_preset_rhyme_syllables"
down_revision: str | None = "0004_quality_rules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE presets ADD COLUMN IF NOT EXISTS rhyme_scheme VARCHAR(20)")
    op.execute("ALTER TABLE presets ADD COLUMN IF NOT EXISTS syllables_min INTEGER")
    op.execute("ALTER TABLE presets ADD COLUMN IF NOT EXISTS syllables_max INTEGER")


def downgrade() -> None:
    op.execute("ALTER TABLE presets DROP COLUMN IF EXISTS syllables_max")
    op.execute("ALTER TABLE presets DROP COLUMN IF EXISTS syllables_min")
    op.execute("ALTER TABLE presets DROP COLUMN IF EXISTS rhyme_scheme")
