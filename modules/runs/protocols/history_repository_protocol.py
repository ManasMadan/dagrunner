"""The interface of the `state_history` table."""

from collections.abc import Sequence
from typing import Protocol

from core.types import RunId
from modules.runs.dto.state_change_dto import StateChange


class HistoryRepository(Protocol):
    """The `state_history` table: one record per event fired on a run."""

    def append(self, record: StateChange) -> None:
        """Add a record."""
        ...

    def for_run(self, run_id: RunId) -> Sequence[StateChange]:
        """Read a run's records, oldest first."""
        ...
