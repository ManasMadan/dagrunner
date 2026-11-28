"""The shared engine on a real Postgres: dead pooled connections, and the two timeouts."""

import psycopg
import pytest
from sqlalchemy import Integer, func, select, text, type_coerce
from sqlalchemy.exc import OperationalError

from core.database.engine import create_engine_for

pytestmark = pytest.mark.integration

BACKEND_PID = select(type_coerce(func.pg_backend_pid(), Integer))


def test_a_pooled_connection_killed_on_the_server_is_replaced(db_url: str) -> None:
    """After Postgres drops the pool's connection (as a restart does), the next use still works."""
    engine = create_engine_for(db_url)
    try:
        with engine.connect() as connection:
            first_pid = connection.execute(BACKEND_PID).scalar_one()
        with psycopg.connect(db_url, autocommit=True) as admin:
            admin.execute("SELECT pg_terminate_backend(%s)", (first_pid,))
        with engine.connect() as connection:
            second_pid = connection.execute(BACKEND_PID).scalar_one()
        assert second_pid != first_pid
    finally:
        engine.dispose()


def test_the_timeouts_are_set_on_every_connection(db_url: str) -> None:
    """Both timeouts reach the session in milliseconds, beside the UTC time zone."""
    engine = create_engine_for(db_url, statement_timeout_s=30, lock_timeout_s=0.5)
    try:
        with engine.connect() as connection:
            show = [
                connection.execute(text(f"SHOW {name}")).scalar_one()
                for name in ("statement_timeout", "lock_timeout", "timezone")
            ]
        assert show == ["30s", "500ms", "UTC"]
    finally:
        engine.dispose()


def test_a_statement_past_its_timeout_is_cancelled(db_url: str) -> None:
    """A query that runs past the statement timeout fails instead of hanging its caller."""
    engine = create_engine_for(db_url, statement_timeout_s=0.1, lock_timeout_s=0.1)
    try:
        with engine.connect() as connection, pytest.raises(OperationalError, match="statement"):
            connection.execute(text("SELECT pg_sleep(5)"))
    finally:
        engine.dispose()


def test_without_timeouts_nothing_is_limited(db_url: str) -> None:
    """Migrations and LangGraph's own connections run with Postgres's default: no limit."""
    engine = create_engine_for(db_url)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SHOW statement_timeout")).scalar_one() == "0"
        with psycopg.connect(db_url) as checkpointer_like:
            row = checkpointer_like.execute("SHOW statement_timeout").fetchone()
        assert row == ("0",)
    finally:
        engine.dispose()
