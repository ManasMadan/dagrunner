"""The transaction and the engine's sessions, whatever the server is configured with."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from psycopg import sql

from apps.postgres_unit_of_work import PostgresUnitOfWork, make_uow_factory
from core.database.engine import create_engine_for
from core.types import new_run_id
from tests.support.builders import new_run
from tests.support.database import admin, database_name

pytestmark = pytest.mark.integration


def test_timestamps_come_back_in_utc_whatever_the_database_timezone(db_url: str) -> None:
    admin(
        db_url,
        sql.SQL("ALTER DATABASE {} SET timezone = 'Asia/Kolkata'").format(
            sql.Identifier(database_name(db_url))
        ),
    )
    engine = create_engine_for(db_url)
    uow_factory = make_uow_factory(engine)
    at = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
    with uow_factory() as uow:
        run = uow.runs.insert(new_run(), new_run_id(), at)
        uow.commit()
    with uow_factory() as uow:
        stored = uow.runs.get(run.id)
    engine.dispose()
    assert stored is not None
    assert stored.created_at == at
    assert stored.created_at.utcoffset() == timedelta(0)


def test_a_unit_of_work_rolls_back_unless_committed(
    uow_factory: Callable[[], PostgresUnitOfWork],
) -> None:
    at = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
    with uow_factory() as uow:
        dropped = uow.runs.insert(new_run(), new_run_id(), at)
    with uow_factory() as uow:
        kept = uow.runs.insert(new_run(), new_run_id(), at)
        uow.commit()
    with uow_factory() as uow:
        assert uow.runs.get(dropped.id) is None
        assert uow.runs.get(kept.id) == kept
