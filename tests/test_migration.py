"""The migration and the models describe the same schema, and the migration can be undone."""

import ast
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from apps.postgres_unit_of_work import make_uow_factory
from core.database.base_model import Base, is_ours
from core.database.engine import create_engine_for
from core.database.errors import DatabaseError
from core.types import new_run_id
from modules.runs import Resume, RunFilter
from modules.runs.repositories.run_repository import PostgresRunRepository
from tests.support.database import ALEMBIC_INI, alembic_config, schema_details, tables
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples

ROOT = Path(__file__).resolve().parents[1]
STRING_KEYED = TypeAdapter(dict[str, object])
NODES_BY_RUN = TypeAdapter(list[tuple[UUID, list[str]]])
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


@pytest.mark.integration
def test_a_run_queued_before_creation_set_its_nodes_gets_its_entry_nodes(
    db_url: str, clock: FakeClock
) -> None:
    """A queued run with no segment nodes is given its version's entry nodes on upgrade; a run
    that already has nodes, or is past `queued`, is left alone.

    The runs go in as plain SQL, since the models describe the newest schema, not 0001's.
    """
    command.downgrade(alembic_config(db_url), "0001")
    engine = create_engine_for(db_url)
    register_samples(make_uow_factory(engine), clock)
    engine.dispose()
    empty, has_nodes, cancelled = new_run_id(), new_run_id(), new_run_id()
    with psycopg.connect(db_url, autocommit=True) as connection:
        for run_id, state, nodes in (
            (empty, "queued", "{}"),
            (has_nodes, "queued", "{a}"),
            (cancelled, "cancelled", "{}"),
        ):
            connection.execute(
                "INSERT INTO runs (id, workflow_name, workflow_version, tenant_id, state, input,"
                " trigger, segment_nodes, segment, current_nodes, node_attempts, created_at)"
                " VALUES (%s, 'two_pools', 1, 'a', %s, '{}', 'api', %s, 0, '{}', '{}', now())",
                (run_id, state, nodes),
            )
    command.upgrade(alembic_config(db_url), "head")
    with psycopg.connect(db_url) as connection:
        rows: object = connection.execute("SELECT id, segment_nodes FROM runs").fetchall()
    found = dict(NODES_BY_RUN.validate_python(rows))
    assert [found[run] for run in (empty, has_nodes, cancelled)] == [["split"], ["a"], []]


def test_a_request_and_a_decision_stored_before_pause_ids_still_load(db_url: str) -> None:
    # Rows written before 0003 have no pause ID. They get one no pause has, so the run is
    # asked for its approval again rather than failing to load; a downgrade takes it back off.
    command.downgrade(alembic_config(db_url), "0002")
    request = '{"node": "gate", "payload": {}, "requested_at": "2026-11-27T09:00:00Z"}'
    with psycopg.connect(db_url, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO runs (id, workflow_name, workflow_version, tenant_id, state, input,"
            " trigger, segment_nodes, segment, current_nodes, node_attempts, created_at,"
            " approval_request, resume)"
            " VALUES (%s, 'gated', 1, 'a', 'awaiting_approval', '{}', 'api', '{}', 1, '{}',"
            " '{}', now(), %s, '{\"decision\": \"approve\"}')",
            (new_run_id(), request),
        )
    command.upgrade(alembic_config(db_url), "head")
    engine = create_engine_for(db_url)
    with Session(engine) as session:
        (run,) = PostgresRunRepository(session).list(RunFilter(), 10, None)
    engine.dispose()
    assert run.approval_request is not None
    assert (run.approval_request.interrupt_id, run.resume, run.segment_attempts) == (
        "unknown",
        # 0004 adds the empty response every stored decision now carries.
        Resume("unknown", {"decision": "approve", "response": None}),
        0,
    )
    command.downgrade(alembic_config(db_url), "0002")
    with psycopg.connect(db_url) as connection:
        row = connection.execute("SELECT approval_request, resume FROM runs").fetchone()
    assert row is not None
    assert row[1] == {"decision": "approve"}
    assert "interrupt_id" not in STRING_KEYED.validate_python(row[0])


@pytest.mark.integration
def test_a_decision_stored_before_responses_gets_an_empty_one(db_url: str) -> None:
    # A decision stored before 0004 has no `response`, and the node's decision type requires
    # one, so the run would fail on resume; it gets `null`, and a downgrade takes it back off.
    command.downgrade(alembic_config(db_url), "0003")
    resume = (
        '{"interrupt_id": "i-1",'
        ' "decision": {"decision": "approve", "decided_by": "ana", "comment": null}}'
    )
    with psycopg.connect(db_url, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO runs (id, workflow_name, workflow_version, tenant_id, state, input,"
            " trigger, segment_nodes, segment, current_nodes, node_attempts, created_at,"
            " resume, segment_attempts)"
            " VALUES (%s, 'gated', 1, 'a', 'ready', '{}', 'api', '{}', 1, '{}',"
            " '{}', now(), %s, 0)",
            (new_run_id(), resume),
        )
    command.upgrade(alembic_config(db_url), "head")
    engine = create_engine_for(db_url)
    with Session(engine) as session:
        (run,) = PostgresRunRepository(session).list(RunFilter(), 10, None)
    engine.dispose()
    assert run.resume == Resume(
        "i-1", {"decision": "approve", "decided_by": "ana", "comment": None, "response": None}
    )
    command.downgrade(alembic_config(db_url), "0003")
    with psycopg.connect(db_url) as connection:
        row = connection.execute("SELECT resume FROM runs").fetchone()
    assert row is not None
    stored = STRING_KEYED.validate_python(row[0])
    assert "response" not in STRING_KEYED.validate_python(stored["decision"])
