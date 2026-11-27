"""Helpers for making, migrating and inspecting test databases."""

from pathlib import Path

import psycopg
from alembic.config import Config
from psycopg import sql
from psycopg.rows import args_row, scalar_row
from sqlalchemy import make_url

from core.database.base_model import Base

ALEMBIC_INI = Path(__file__).parents[2] / "alembic.ini"


def with_database(url: str, name: str) -> str:
    """Return `url` pointing at another database on the same server."""
    return make_url(url).set(database=name).render_as_string(hide_password=False)


def database_name(url: str) -> str:
    """Return the name of the database `url` points at."""
    name = make_url(url).database
    assert name is not None
    return name


def admin(url: str, statement: sql.Composed) -> None:
    """Run one statement that cannot run inside a transaction, such as CREATE DATABASE."""
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(statement)


def alembic_config(url: str) -> Config:
    """Return an Alembic config aimed at `url`."""
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", url)
    return config


def tables(url: str) -> set[str]:
    """Name every table in the public schema."""
    with psycopg.connect(url) as connection, connection.cursor(row_factory=scalar_row) as cursor:
        names: list[object] = cursor.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    return {str(name) for name in names}


def pair(name: str, definition: str) -> tuple[str, str]:
    """Read a row of a name and its definition."""
    return name, definition


def schema_details(url: str) -> tuple[dict[str, str], dict[str, str]]:
    """Return our tables' constraints and indexes, each by name with its full definition."""
    ours = sorted(Base.metadata.tables)
    with (
        psycopg.connect(url) as connection,
        connection.cursor(row_factory=args_row(pair)) as cursor,
    ):
        constraints = cursor.execute(
            "SELECT c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c"
            " JOIN pg_class t ON t.oid = c.conrelid WHERE t.relname = ANY(%s)",
            (ours,),
        ).fetchall()
        indexes = cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes"
            " WHERE schemaname = 'public' AND tablename = ANY(%s)",
            (ours,),
        ).fetchall()
    return dict(constraints), dict(indexes)
