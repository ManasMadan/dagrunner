"""The listener that writes the state history."""

from modules.runs.dto.state_change_dto import StateChange
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWork


class HistoryListener:
    """Appends one `state_history` row per event, in the transaction of the state change.

    Because it writes through the same unit of work, the timeline can never disagree with the
    state (spec section 6, point 27).
    """

    def on_change(self, uow: RunsUnitOfWork, change: StateChange) -> None:
        """Record the change."""
        uow.history.append(change)
