"""The engine every unit of work and migration runs on."""

from sqlalchemy import Engine, create_engine, make_url


def create_engine_for(
    url: str, *, statement_timeout_s: float | None = None, lock_timeout_s: float | None = None
) -> Engine:
    """Build an engine on psycopg 3 for a Postgres URL.

    The URL may name a driver or not (`postgresql://` is the form psycopg and LangGraph's
    checkpointer take); without this, SQLAlchemy would reach for psycopg2, which is not installed.
    Every session runs in UTC, so timestamps come back in UTC whatever the server or database
    is set to.

    The pool pings a connection before handing it out, so one that died with a Postgres restart
    is replaced instead of failing the first request after it. The processes pass both timeouts,
    so a statement stuck on a lock or a slow plan fails instead of hanging a loop; migrations
    and tests leave them unset (no limit), because a migration may rightly take long.
    """
    options = ["-c timezone=UTC"]
    if statement_timeout_s is not None:
        options.append(f"-c statement_timeout={_milliseconds(statement_timeout_s)}")
    if lock_timeout_s is not None:
        options.append(f"-c lock_timeout={_milliseconds(lock_timeout_s)}")
    return create_engine(
        make_url(url).set(drivername="postgresql+psycopg"),
        connect_args={"options": " ".join(options)},
        pool_pre_ping=True,
    )


def _milliseconds(seconds: float) -> int:
    """Postgres reads a bare timeout number as milliseconds."""
    return round(seconds * 1000)
