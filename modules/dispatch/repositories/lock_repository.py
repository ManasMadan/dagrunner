"""Advisory locks held until the transaction ends."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session


class PostgresLockRepository:
    """Takes `pg_advisory_xact_lock`s, which Postgres releases at commit or rollback."""

    def __init__(self, session: Session) -> None:
        """Use `session`, which the unit of work owns."""
        self._session = session

    def acquire(self, keys: Sequence[str]) -> None:
        """Take a lock per key in sorted order, so two writers can never wait on each other."""
        for key in sorted(set(keys)):
            self._session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
