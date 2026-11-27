"""Which run event records how a segment ended: the outcome table of spec section 9."""

from modules.runs.dto.finished_dto import Finished
from modules.runs.dto.node_failed_dto import NodeFailed
from modules.runs.dto.paused_dto import Paused
from modules.runs.dto.released_dto import Released
from modules.runs.dto.segment_outcome_dto import SegmentOutcome
from modules.runs.dto.stopped_dto import Stopped
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState


def event_for(state: RunState, outcome: SegmentOutcome, will_retry: bool) -> RunEvent:
    """Return the event that records `outcome` for a run in `state`.

    In `cancelling` every outcome confirms the cancel: the work the segment did is dropped.
    A `Cancelled` outcome always asks for `confirm_cancel`, so reported for a run that is not
    cancelling it is refused by the run machine rather than turned into something else.
    `will_retry` is the retry policy's answer for a node failure and is ignored otherwise.
    """
    if state is RunState.CANCELLING:
        return RunEvent.CONFIRM_CANCEL
    match outcome:
        case Finished():
            return RunEvent.SUCCEED
        case Paused():
            return RunEvent.PAUSE_FOR_APPROVAL
        case Stopped():
            return RunEvent.HAND_OFF
        case NodeFailed():
            return RunEvent.SCHEDULE_RETRY if will_retry else RunEvent.FAIL
        case Released():
            return RunEvent.RELEASE
        case _:
            # Only `Cancelled` is left.
            return RunEvent.CONFIRM_CANCEL
