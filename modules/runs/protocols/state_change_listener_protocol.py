"""The interface of whatever hears about each event fired on a run."""

from typing import Protocol

from modules.runs.dto.state_change_dto import StateChange
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWork


class StateChangeListener(Protocol):
    """Hears about every successful event, inside the transaction that made the change.

    A listener writes through `uow`, so what it records commits or rolls back with the state.
    """

    def on_change(self, uow: RunsUnitOfWork, change: StateChange) -> None:
        """React to one state change."""
        ...
