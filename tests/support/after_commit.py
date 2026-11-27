"""Stands in for the `dispatch` and `admit` calls an operation makes after its commit."""

from collections.abc import Callable

from apps.postgres_unit_of_work import PostgresUnitOfWork
from modules.runs import RunFilter, RunState

type Factory = Callable[[], PostgresUnitOfWork]


class AfterCommitCalls:
    """Records each call and the states of every run as committed at that moment.

    It reads through its own unit of work, so it sees only what the operation has committed.
    """

    def __init__(self, uow_factory: Factory) -> None:
        """Start with no calls."""
        self._uow_factory = uow_factory
        self.calls: list[str] = []
        self.seen: list[tuple[RunState, ...]] = []

    def dispatch(self) -> None:
        """Record a dispatch."""
        self._record("dispatch")

    def admit(self, workflow_name: str) -> None:
        """Record an admission for the workflow."""
        self._record(f"admit:{workflow_name}")

    def _record(self, call: str) -> None:
        self.calls.append(call)
        with self._uow_factory() as uow:
            self.seen.append(tuple(run.state for run in uow.runs.list(RunFilter(), 10, None)))


def broken(*_: object) -> None:
    """A dispatch or admit whose broker or database is down."""
    raise RuntimeError("broker down")
