"""референсы и правила генерации

Revision ID: 0003_reference_library
Revises: 0002_song_kind_analysis
Create Date: 2026-12-09

Папки референсов, их тексты, глобальные правила и привязка песни к папке.
Стартовый набор правил сеется здесь же идемпотентно: повторный запуск не
создаёт дублей, а удалённые пользователем правила не возвращаются.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_reference_library"
down_revision: str | None = "0002_song_kind_analysis"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEED_RULES: tuple[dict[str, str | int], ...] = (
    {
        "seed_key": "forbidden_verbs_copula",
        "category": "forbidden_verbs",
        "title": "Глаголы-связки вместо действия",
        "text": (
            "«Являться», «находиться», «пребывать», «существовать» описывают "
            "состояние книжно и занимают слог; в рэп-строке обычно сильнее звучит "
            "конкретный глагол действия."
        ),
        "source": "Википедия: «Канцелярит»",
        "position": 0,
    },
    {
        "seed_key": "forbidden_verbs_bureaucratic",
        "category": "forbidden_verbs",
        "title": "Канцелярские обороты",
        "text": (
            "«Осуществлять», «производить», «иметь место» — канцеляризмы: они "
            "удлиняют строку и прячут действие. Замени их простым глаголом: "
            "«делать», «жать», «брать»."
        ),
        "source": "Википедия: «Канцелярит»",
        "position": 1,
    },
    {
        "seed_key": "forbidden_verbs_empty",
        "category": "forbidden_verbs",
        "title": "Лишние глаголы",
        "text": (
            "Если глагол не добавляет действия или образа, а только держит ритм, "
            "попробуй без него: плотность смысла на ударный слог вырастет."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 2,
    },
    {
        "seed_key": "forbidden_verbs_endings",
        "category": "forbidden_verbs",
        "title": "Однообразные глагольные окончания",
        "text": (
            "Глаголы с одинаковым окончанием в конце соседних строк тянут рифму "
            "к предсказуемости; меняй форму и место глагола в строке."
        ),
        "source": "Википедия: «Рифма»",
        "position": 3,
    },
    {
        "seed_key": "forbidden_words_stamps",
        "category": "forbidden_words",
        "title": "Слова-штампы без причины",
        "text": (
            "«Судьба», «душа», «сердце», «ночь», «огонь», «путь» сами по себе не "
            "создают образа; оставляй их, только если за словом стоит конкретная "
            "сцена."
        ),
        "source": "Википедия: «Речевой штамп»",
        "position": 0,
    },
    {
        "seed_key": "forbidden_words_abstractions",
        "category": "forbidden_words",
        "title": "Абстракции вместо деталей",
        "text": (
            "«Мир», «жизнь», «мечта» звучат обобщённо; деталь вроде «билет в "
            "кармане» или «холодный чай» запоминается лучше."
        ),
        "source": "Википедия: «Речевой штамп»",
        "position": 1,
    },
    {
        "seed_key": "forbidden_words_bookish",
        "category": "forbidden_words",
        "title": "Книжность в разговорной подаче",
        "text": (
            "Обороты «в рамках», «в целях», «в контексте» выбивают из живой речи; "
            "в рэпе голос должен звучать как разговор."
        ),
        "source": "Википедия: «Канцелярит»",
        "position": 2,
    },
    {
        "seed_key": "forbidden_words_repeat",
        "category": "forbidden_words",
        "title": "Повтор одной мысли",
        "text": (
            "Не пересказывай одну и ту же мысль другими словами ради объёма: "
            "второй повтор обычно слабее первого и размывает куплет."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 3,
    },
    {
        "seed_key": "rhyme_square_scheme",
        "category": "rhyme",
        "title": "Симметричные схемы",
        "text": (
            "Схема ААББ с точными окончаниями подряд звучит «квадратно»; чередуй "
            "схемы и положение рифмы, чтобы фраза дышала."
        ),
        "source": "Википедия: «Рифма»",
        "position": 0,
    },
    {
        "seed_key": "rhyme_verb_pairs",
        "category": "rhyme",
        "title": "Глагольные рифмы",
        "text": (
            "Рифмы вида «-ать/-ить» («терять — искать») слишком лёгкие и "
            "предсказуемые; ищи существительные, прилагательные и неожиданные пары."
        ),
        "source": "Википедия: «Рифма»",
        "position": 1,
    },
    {
        "seed_key": "rhyme_cliche_pairs",
        "category": "rhyme",
        "title": "Баяльные пары",
        "text": (
            "«Любовь — кровь», «розы — слёзы», «пути — идти» считываются как "
            "клише; строка с такой рифмой редко звучит лично."
        ),
        "source": "Википедия: «Речевой штамп»",
        "position": 2,
    },
    {
        "seed_key": "rhyme_slant_multisyllabic",
        "category": "rhyme",
        "title": "Неточные и многосложные рифмы",
        "text": (
            "Ассонансные и многосложные рифмы («город — холодный», «память — "
            "плавит») звучат современнее точных и оставляют свободу смыслу."
        ),
        "source": "Википедия: «Рифма»",
        "position": 3,
    },
    {
        "seed_key": "rhyme_internal_enjambment",
        "category": "rhyme",
        "title": "Внутренние рифмы и перенос",
        "text": (
            "Внутренняя рифма и перенос (enjambment) связывают строки в поток и "
            "сбивают монотонность конца строки; используй их как приём, а не "
            "украшение."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 4,
    },
    {
        "seed_key": "line_length_varied",
        "category": "line_length",
        "title": "Разная длина строк",
        "text": (
            "Одинаковая длина строк подряд быстро утомляет; чередуй короткие и "
            "длинные строки, сохраняя общий пульс."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 0,
    },
    {
        "seed_key": "line_length_syllables",
        "category": "line_length",
        "title": "Слоги под бит",
        "text": (
            "Считай слоги под бит: строка должна укладываться в такт, иначе даже "
            "хороший текст «спотыкается» на читке."
        ),
        "source": "Википедия: «Рэп»",
        "position": 1,
    },
    {
        "seed_key": "line_length_split_long",
        "category": "line_length",
        "title": "Длинная строка",
        "text": (
            "Длинную строку можно разбить на две короткие с внутренней рифмой — "
            "так проще удержать дыхание и попасть в бит."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 2,
    },
    {
        "seed_key": "line_length_short_punch",
        "category": "line_length",
        "title": "Короткая строка как удар",
        "text": (
            "Короткая строка в конце куплета работает как панчлайн, если перед ней "
            "была плотная длинная."
        ),
        "source": "Википедия: «Хип-хоп»",
        "position": 3,
    },
    {
        "seed_key": "structure_verse_length",
        "category": "structure",
        "title": "Длина куплета",
        "text": (
            "Куплет в 8–16 строк обычно вмещает одну мысль, и слушатель не теряет "
            "нить; длиннее — уже нужен сильный поворот."
        ),
        "source": "Википедия: «Рэп»",
        "position": 0,
    },
    {
        "seed_key": "structure_short_chorus",
        "category": "structure",
        "title": "Короткий припев",
        "text": (
            "Припев делай короче куплета и запоминающимся: одна мысль, "
            "повторяемый ритм, минимум новых слов."
        ),
        "source": "Википедия: «Хип-хоп»",
        "position": 1,
    },
    {
        "seed_key": "structure_chorus_lead_in",
        "category": "structure",
        "title": "Подводка к припеву",
        "text": (
            "Одна-две строки подводки готовят смысловой переход к припеву; без неё "
            "припев звучит как отдельная песня."
        ),
        "source": "Википедия: «Рэп»",
        "position": 2,
    },
    {
        "seed_key": "structure_bridge_optional",
        "category": "structure",
        "title": "Бридж по необходимости",
        "text": (
            "Бридж нужен, только если он меняет угол зрения на историю; иначе "
            "лучше ещё один куплет или короткий проигрыш."
        ),
        "source": "Википедия: «Хип-хоп»",
        "position": 3,
    },
    {
        "seed_key": "structure_one_idea",
        "category": "structure",
        "title": "Одна мысль на куплет",
        "text": (
            "Держи одну главную мысль на куплет: вторая тема размывает фокус, её "
            "лучше вынести в следующий куплет."
        ),
        "source": "Википедия: «Стихосложение»",
        "position": 4,
    },
    {
        "seed_key": "style_conversational",
        "category": "style",
        "title": "Разговорная подача",
        "text": (
            "Сокращения, разговорные конструкции и живая интонация ближе рэпу, чем "
            "литературная гладкость; читай строку так, как сказал бы вслух."
        ),
        "source": "Википедия: «Рэп»",
        "position": 0,
    },
    {
        "seed_key": "style_show_dont_tell",
        "category": "style",
        "title": "Показывай, а не объясняй",
        "text": (
            "Сцена и действие запоминаются лучше прямого вывода «мне плохо»: "
            "покажи детали, и эмоция появится сама."
        ),
        "source": "Википедия: «Речевой штамп»",
        "position": 1,
    },
    {
        "seed_key": "style_single_voice",
        "category": "style",
        "title": "Единый голос",
        "text": (
            "Держи единый голос: сленг, обращения и уровень пафоса не должны "
            "скакать от строки к строке без причины."
        ),
        "source": "Википедия: «Речевой штамп»",
        "position": 2,
    },
    {
        "seed_key": "style_read_aloud",
        "category": "style",
        "title": "Проверка вслух",
        "text": (
            "Проверяй строку вслух: если на читке сбивается дыхание или теряется "
            "смысл, упрости формулировку."
        ),
        "source": "Википедия: «Рэп»",
        "position": 3,
    },
    {
        "seed_key": "style_everyday_details",
        "category": "style",
        "title": "Бытовая конкретика",
        "text": (
            "Бытовые детали и самоирония — часть жанра; не бойся их, если они "
            "работают на смысл, а не заменяют его."
        ),
        "source": "Википедия: «Хип-хоп»",
        "position": 4,
    },
)


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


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
    if not _has_table("reference_folders"):
        op.create_table(
            "reference_folders",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column(
                "index_status",
                sa.String(length=20),
                server_default="idle",
                nullable=False,
            ),
            sa.Column("index_error", sa.Text(), nullable=True),
            sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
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
            sa.UniqueConstraint("name", name="uq_reference_folders_name"),
        )

    if not _has_table("reference_texts"):
        op.create_table(
            "reference_texts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "folder_id",
                sa.Integer(),
                sa.ForeignKey("reference_folders.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("title", sa.String(length=300), nullable=False),
            sa.Column(
                "source", sa.String(length=20), server_default="paste", nullable=False
            ),
            sa.Column("filename", sa.String(length=500), nullable=True),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column(
                "index_status",
                sa.String(length=20),
                server_default="pending",
                nullable=False,
            ),
            sa.Column("index_error", sa.Text(), nullable=True),
            sa.Column(
                "chunks_count", sa.Integer(), server_default="0", nullable=False
            ),
            sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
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
        )
        op.create_index(
            "ix_reference_texts_folder_id", "reference_texts", ["folder_id"]
        )

    if not _has_table("rules"):
        op.create_table(
            "rules",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("category", sa.String(length=50), nullable=False),
            sa.Column("title", sa.String(length=300), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("source", sa.String(length=300), nullable=True),
            sa.Column(
                "is_active", sa.Boolean(), server_default="true", nullable=False
            ),
            sa.Column(
                "is_default", sa.Boolean(), server_default="false", nullable=False
            ),
            sa.Column("seed_key", sa.String(length=100), nullable=True),
            sa.Column("position", sa.Integer(), server_default="0", nullable=False),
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
            sa.UniqueConstraint("seed_key", name="uq_rules_seed_key"),
        )

    op.execute(
        "ALTER TABLE songs "
        "ADD COLUMN IF NOT EXISTS reference_folder_id INTEGER "
        "REFERENCES reference_folders(id) ON DELETE SET NULL"
    )
    _seed_rules(op.get_bind())


def downgrade() -> None:
    op.execute("ALTER TABLE songs DROP COLUMN IF EXISTS reference_folder_id")
    op.drop_table("rules")
    op.drop_index("ix_reference_texts_folder_id", table_name="reference_texts")
    op.drop_table("reference_texts")
    op.drop_table("reference_folders")
