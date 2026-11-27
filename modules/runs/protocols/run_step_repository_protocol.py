"""The interface of the `run_steps` table."""

from collections.abc import Sequence
from typing import Protocol

from core.types import RunId
from modules.runs.dto.run_step_dto import RunStep


class RunStepRepository(Protocol):
    """The `run_steps` table: one record per node that finished."""

    def append(self, record: RunStep) -> None:
        """Add a record."""
        ...

    def for_run(self, run_id: RunId) -> Sequence[RunStep]:
        """Read a run's records, oldest first."""
        ...
