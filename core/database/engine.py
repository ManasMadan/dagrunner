"""The engine every unit of work and migration runs on."""

from sqlalchemy import Engine, create_engine, make_url


def create_engine_for(url: str) -> Engine:
    """Build an engine on psycopg 3 for a Postgres URL.

    The URL may name a driver or not (`postgresql://` is the form psycopg and LangGraph's
    checkpointer take); without this, SQLAlchemy would reach for psycopg2, which is not installed.
    Every session runs in UTC, so timestamps come back in UTC whatever the server or database
    is set to.
    """
    return create_engine(
        make_url(url).set(drivername="postgresql+psycopg"),
        connect_args={"options": "-c timezone=UTC"},
    )
