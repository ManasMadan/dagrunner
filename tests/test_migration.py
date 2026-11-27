"""The migration and the models describe the same schema, and the migration can be undone."""

import ast
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext

from core.database.base_model import Base, is_ours
from core.database.engine import create_engine_for
from core.database.errors import DatabaseError
from tests.support.database import ALEMBIC_INI, alembic_config, schema_details, tables

ROOT = Path(__file__).resolve().parents[1]
OUR_TABLES = {
    "workflow_versions",
    "runs",
    "run_steps",
    "approvals",
    "schedules",
    "state_history",
}
LANGGRAPH_TABLES = {
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
}


def test_env_imports_every_model_file() -> None:
    # The tests load every model through the unit of work, so the drift tests below would not
    # notice a model that migrations/env.py forgot; this reads env.py's imports instead.
    tree = ast.parse((ROOT / "migrations" / "env.py").read_text())
    imported = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    }
    models = {
        ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for path in (ROOT / "modules").glob("*/models/*.py")
    }
    assert len(models) == len(OUR_TABLES)
    assert models <= imported


@pytest.mark.integration
def test_the_migration_matches_the_models(db_url: str) -> None:
    assert set(Base.metadata.tables) == OUR_TABLES
    engine = create_engine_for(db_url)
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"include_name": is_ours, "compare_type": True}
        )
        assert compare_metadata(context, Base.metadata) == []
    engine.dispose()


@pytest.mark.integration
def test_the_migration_builds_the_same_constraints_and_indexes_as_the_models(
    db_url: str, empty_db_url: str
) -> None:
    # compare_metadata does not look at CHECK constraints or partial-index predicates, so the
    # two schemas are compared by the definitions Postgres itself reports.
    engine = create_engine_for(empty_db_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    constraints, indexes = schema_details(empty_db_url)
    assert schema_details(db_url) == (constraints, indexes)
    assert "ck_runs_trigger" in constraints
    assert "ck_state_history_event" in constraints
    assert "uq_runs_schedule_tick" in indexes


@pytest.mark.integration
def test_downgrade_leaves_only_langgraph_and_upgrade_brings_everything_back(db_url: str) -> None:
    before = schema_details(db_url)
    command.downgrade(alembic_config(db_url), "base")
    assert tables(db_url) == LANGGRAPH_TABLES | {"alembic_version"}
    command.upgrade(alembic_config(db_url), "head")
    assert tables(db_url) == LANGGRAPH_TABLES | {"alembic_version"} | OUR_TABLES
    assert schema_details(db_url) == before


def test_migrating_without_a_url_is_refused() -> None:
    with pytest.raises(DatabaseError, match=r"sqlalchemy\.url"):
        command.upgrade(Config(ALEMBIC_INI), "head")
