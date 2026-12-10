"""правила качества текста

Revision ID: 0004_quality_rules
Revises: 0003_reference_library
Create Date: 2026-12-09

Три стартовых правила против типовых слабых мест: саморифмы, одинаковых
зачинов и пересказа одной мысли. Сеются идемпотентно: повторный запуск не
создаёт дублей, а удалённые пользователем правила не возвращаются.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_quality_rules"
down_revision: str | None = "0003_reference_library"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED_RULES: tuple[dict[str, str | int], ...] = (
    {
        "seed_key": "rhyme_self_rhyme",
        "category": "rhyme",
        "title": "Саморифма",
        "text": (
            "Не рифмуй слово с самим собой, его же формой или однокоренным: "
            "«дорога — дороги», «люблю — любя» слышатся как оговорка, а не как "
            "рифма. Меняй вторую строку целиком, а не окончание."
        ),
        "source": "Википедия: «Рифма»",
        "position": 5,
    },
    {
        "seed_key": "style_same_line_start",
        "category": "style",
        "title": "Одинаковые зачины",
        "text": (
            "Не начинай несколько строк одним и тем же словом: слушатель ловит "
            "ритм списка вместо фразы. Переставь слова так, чтобы мысль начиналась "
            "с разного."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 5,
    },
    {
        "seed_key": "style_rephrase_idea",
        "category": "style",
        "title": "Пересказ мысли",
        "text": (
            "Не пересказывай одну мысль другими словами: если строка повторяет "
            "предыдущую по смыслу, оставь ту, что конкретнее, а вторую перепиши "
            "или убери."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 6,
    },
)


def _seed_rules(connection) -> None:
    statement = sa.text(
        """
        INSERT INTO rules (
            category, title, text, source, is_active, is_default, seed_key, position
        )
        VALUES (
            :category, :title, :text, :source, true, true, :seed_key, :position
        )
        ON CONFLICT (seed_key) DO NOTHING
        """
    )
    for rule in SEED_RULES:
        connection.execute(statement, rule)


def upgrade() -> None:
    _seed_rules(op.get_bind())


def downgrade() -> None:
    statement = sa.text("DELETE FROM rules WHERE seed_key = :seed_key")
    for rule in SEED_RULES:
        op.get_bind().execute(statement, {"seed_key": rule["seed_key"]})
