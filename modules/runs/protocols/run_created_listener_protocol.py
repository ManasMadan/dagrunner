"""The interface of whatever hears about each run created."""

from typing import Protocol

from modules.runs.dto.run_dto import Run
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWork


class RunCreatedListener(Protocol):
    """Hears about every run created, inside the transaction that created it."""

    def on_created(self, uow: RunsUnitOfWork, run: Run) -> None:
        """React to one new run."""
        ...
