"""Which actions a caller may take on a run, read from the run machine."""

import pytest

from modules.runs import RunState
from modules.runs.services.available_actions import available_actions

S = RunState


@pytest.mark.parametrize(
    ("state", "actions"),
    [
        (S.QUEUED, ["cancel"]),
        (S.READY, ["cancel"]),
        (S.DISPATCHED, ["cancel"]),
        (S.RUNNING, ["cancel"]),
        (S.RETRY_WAIT, ["cancel"]),
        (S.AWAITING_APPROVAL, ["approve", "cancel", "reject"]),
        (S.CANCELLING, []),
        (S.FAILED, ["replay"]),
        (S.SUCCEEDED, []),
        (S.REJECTED, []),
        (S.CANCELLED, []),
    ],
)
def test_available_actions(state: RunState, actions: list[str]) -> None:
    """An action is offered when the machine permits one of its events in that state."""
    assert available_actions(state) == actions
