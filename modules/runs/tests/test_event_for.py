"""Which event records a segment's outcome: the table of spec section 9."""

import pytest

from core.errors import BaseError
from modules.runs import (
    Cancelled,
    Finished,
    NodeFailed,
    Paused,
    Released,
    RunEvent,
    RunState,
    SegmentOutcome,
    Stopped,
)
from modules.runs.services.event_for import event_for

R, C = RunState.RUNNING, RunState.CANCELLING
E = RunEvent
ERR = BaseError("boom", type="RuntimeError")


@pytest.mark.parametrize(
    ("state", "outcome", "will_retry", "event"),
    [
        (R, Finished({}), False, E.SUCCEED),
        (R, Paused("gate", {}, "i-1"), False, E.PAUSE_FOR_APPROVAL),
        (R, Stopped(("b",)), False, E.HAND_OFF),
        (R, NodeFailed("b", ERR), True, E.SCHEDULE_RETRY),
        (R, NodeFailed("b", ERR), False, E.FAIL),
        (R, Released(), False, E.RELEASE),
        (C, Cancelled(), False, E.CONFIRM_CANCEL),
        (C, Finished({}), False, E.CONFIRM_CANCEL),
        (C, NodeFailed("b", ERR), True, E.CONFIRM_CANCEL),
        (C, Released(), False, E.CONFIRM_CANCEL),
    ],
)
def test_event_for(state: RunState, outcome: SegmentOutcome, will_retry: bool, event: E) -> None:
    """Each outcome maps to its event; in `cancelling` every outcome confirms the cancel."""
    assert event_for(state, outcome, will_retry) is event


def test_a_cancel_reported_for_a_running_run_asks_for_confirm_cancel() -> None:
    """A cancel always asks for `confirm_cancel`; the run machine refuses that in `running`."""
    assert event_for(R, Cancelled(), will_retry=False) is E.CONFIRM_CANCEL
