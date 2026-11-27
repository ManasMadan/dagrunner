"""The transaction: one session that every repository of a unit of work shares."""

from types import TracebackType
from typing import Self

from sqlalchemy.orm import Session


class SqlUnitOfWork:
    """Owns one session. Leaving the `with` block rolls back whatever was not committed.

    A subclass builds its repositories on `self.session`; no connection is taken until one of
    them is used.
    """

    def __init__(self, session: Session) -> None:
        """Take ownership of `session`."""
        self.session = session

    def __enter__(self) -> Self:
        """Start using the transaction."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the session, which rolls back anything not committed."""
        self.session.close()

    def commit(self) -> None:
        """Commit everything written so far."""
        self.session.commit()
