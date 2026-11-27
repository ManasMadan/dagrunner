"""The unit of work the dispatch module reads: the runs module's, plus the advisory locks."""

from collections.abc import Callable
from typing import Protocol

from modules.dispatch.protocols.lock_repository_protocol import LockRepository
from modules.runs.protocols import RunsUnitOfWork


class DispatchUnitOfWork(RunsUnitOfWork, Protocol):
    """The runs module's unit of work with the advisory locks added.

    It extends `RunsUnitOfWork` because admitting and dispatching hand their unit of work to the
    transitioner.
    """

    @property
    def locks(self) -> LockRepository:
        """The advisory locks."""
        ...


type DispatchUnitOfWorkFactory = Callable[[], DispatchUnitOfWork]
