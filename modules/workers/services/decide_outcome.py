"""The outcome table of the supervision machine (spec section 9)."""

from modules.runs import Cancelled, NodeFailed, Paused, Released, SegmentOutcome, SegmentReport
from modules.workers.dto.child_exit_dto import ChildExit
from modules.workers.enums.stop_reason import StopReason
from modules.workers.errors.child_killed_error import ChildKilled
from modules.workers.errors.no_result_error import NoResult
from modules.workers.errors.node_timed_out_error import NodeTimedOut
from modules.workers.errors.out_of_memory_error import OutOfMemory

# A stop reason wins over whatever the child left: the worker stopped it on purpose. The one
# exception is below: a pause reported before a shutdown or a timeout stopped the child.
_BY_REASON: dict[StopReason, SegmentOutcome | None] = {
    StopReason.CANCEL: Cancelled(),
    StopReason.SHUTDOWN: Released(),
    StopReason.LOST: None,
    StopReason.TIMEOUT: NodeFailed(None, NodeTimedOut()),
}


def decide_outcome(
    reason: StopReason | None, report: SegmentReport | None, exit: ChildExit
) -> SegmentOutcome | None:
    """Say what to record for a segment that ended; None means nothing, another worker owns it.

    In order: the stop reason, then the child's report, then how the child died. A pause the
    child reported wins over a shutdown or a timeout: the child had already exited, between the
    parent's polls, and LangGraph has saved that pause. A cancel still cancels, and a lost run
    is still another worker's.
    """
    if isinstance(report, Paused) and reason in {StopReason.SHUTDOWN, StopReason.TIMEOUT}:
        return report
    if reason is not None:
        return _BY_REASON[reason]
    if report is not None:
        return report
    if exit.oom_killed:
        return NodeFailed(None, OutOfMemory())
    if exit.returncode < 0:
        return NodeFailed(None, ChildKilled(exit.returncode))
    return NodeFailed(None, NoResult(exit.returncode))
