"""The interface of a transaction, which each module's unit of work extends."""

from types import TracebackType
from typing import Protocol, Self


class UnitOfWork(Protocol):
    """One transaction. Leaving the `with` block rolls back anything not committed.

    Each module declares the repositories it reads in its own protocol on top of this one.
    """

    def __enter__(self) -> Self:
        """Start the transaction."""
        ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """End the transaction, rolling back whatever was not committed."""
        ...

    def commit(self) -> None:
        """Commit everything written so far."""
        ...
