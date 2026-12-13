import importlib.util
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import inspect, text

from app.config import settings
from app.database import engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
MIGRATION_PATH = (
    BACKEND_DIR
    / "alembic"
    / "versions"
    / "0003_reference_folders_texts_rules.py"
)
QUALITY_MIGRATION_PATH = (
    BACKEND_DIR / "alembic" / "versions" / "0004_quality_rules.py"
)
PRESET_MIGRATION_PATH = (
    BACKEND_DIR / "alembic" / "versions" / "0005_preset_rhyme_syllables.py"
)
PRESET_QUALITY_COLUMNS = {"rhyme_scheme", "syllables_min", "syllables_max"}


def load_migration_module(path=MIGRATION_PATH, name="migration_0003"):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_alembic(*args: str):
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env={**os.environ, "DATABASE_URL": settings.database_url},
        check=True,
        capture_output=True,
    )


def run_migration_head():
    run_alembic("upgrade", "head")


def test_migration_0003_creates_tables_and_seeds_rules():
    module = load_migration_module()
    quality = load_migration_module(QUALITY_MIGRATION_PATH, "migration_0004")
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE rules CASCADE"))
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))

    run_migration_head()

    inspector = inspect(engine)
    assert inspector.has_table("reference_folders")
    assert inspector.has_table("reference_texts")
    assert inspector.has_table("rules")
    song_columns = {column["name"] for column in inspector.get_columns("songs")}
    assert "reference_folder_id" in song_columns
    preset_columns = {column["name"] for column in inspector.get_columns("presets")}
    assert PRESET_QUALITY_COLUMNS <= preset_columns
    text_columns = {column["name"] for column in inspector.get_columns("reference_texts")}
    assert {"folder_id", "text", "index_status", "chunks_count"} <= text_columns

    with engine.connect() as connection:
        seeded = connection.execute(
            text(
                "SELECT category, source, is_default FROM rules "
                "WHERE seed_key IS NOT NULL"
            )
        ).all()
    assert len(seeded) == len(module.SEED_RULES) + len(quality.SEED_RULES)
    assert {row.category for row in seeded} == {
        "forbidden_verbs",
        "forbidden_words",
        "rhyme",
        "line_length",
        "structure",
        "style",
    }
    assert all(row.source for row in seeded)
    assert all(row.is_default for row in seeded)


def test_seed_rules_are_idempotent():
    module = load_migration_module()
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE rules CASCADE"))

    with engine.begin() as connection:
        module._seed_rules(connection)
        module._seed_rules(connection)
        total = connection.execute(text("SELECT count(*) FROM rules")).scalar_one()

    assert total == len(module.SEED_RULES)


def test_quality_rules_are_seeded_once_and_removed_on_downgrade():
    quality = load_migration_module(QUALITY_MIGRATION_PATH, "migration_0004")
    with engine.begin() as connection:
        connection.execute(text("TRUNCATE rules CASCADE"))

    with engine.begin() as connection:
        quality._seed_rules(connection)
        quality._seed_rules(connection)
        seeded = connection.execute(
            text(
                "SELECT category, is_default FROM rules "
                "WHERE seed_key = ANY(:keys)"
            ),
            {"keys": [rule["seed_key"] for rule in quality.SEED_RULES]},
        ).all()
        connection.execute(
            text("DELETE FROM rules WHERE seed_key = ANY(:keys)"),
            {"keys": [rule["seed_key"] for rule in quality.SEED_RULES]},
        )
        remaining = connection.execute(text("SELECT count(*) FROM rules")).scalar_one()

    assert len(seeded) == len(quality.SEED_RULES)
    assert {row.category for row in seeded} == {"rhyme", "style"}
    assert all(row.is_default for row in seeded)
    assert remaining == 0


def test_preset_quality_columns_migration_upgrade_and_downgrade():
    run_migration_head()
    assert PRESET_QUALITY_COLUMNS <= _preset_columns()

    # Откат за 0005: head ушёл дальше, относительного "-1" уже не хватает.
    run_alembic("downgrade", "0004_quality_rules")
    assert not PRESET_QUALITY_COLUMNS & _preset_columns()

    run_migration_head()
    assert PRESET_QUALITY_COLUMNS <= _preset_columns()


def _preset_columns() -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns("presets")}


def test_reference_style_profile_column_migration_upgrade_and_downgrade():
    run_migration_head()
    assert "style_profile" in _reference_text_columns()

    # Откат за 0006: head ушёл дальше, относительного "-1" уже не хватает.
    run_alembic("downgrade", "0005_preset_rhyme_syllables")
    assert "style_profile" not in _reference_text_columns()

    run_migration_head()
    assert "style_profile" in _reference_text_columns()


def _reference_text_columns() -> set[str]:
    return {
        column["name"]
        for column in inspect(engine).get_columns("reference_texts")
    }


SCENE_STEP_COLUMNS = {
    "id",
    "song_id",
    "position",
    "type",
    "description",
    "block_text",
    "created_at",
    "updated_at",
}


def test_track_scene_steps_migration_upgrade_and_downgrade():
    run_migration_head()
    assert SCENE_STEP_COLUMNS <= _scene_step_columns()
    assert ("song_id", "position") in _scene_step_unique_constraints()

    run_alembic("downgrade", "-1")
    assert not inspect(engine).has_table("scene_steps")

    run_migration_head()
    assert SCENE_STEP_COLUMNS <= _scene_step_columns()


def _scene_step_columns() -> set[str]:
    return {
        column["name"]
        for column in inspect(engine).get_columns("scene_steps")
    }


def _scene_step_unique_constraints() -> set[tuple[str, ...]]:
    return {
        tuple(constraint["column_names"])
        for constraint in inspect(engine).get_unique_constraints("scene_steps")
    }
