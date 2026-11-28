"""The run's states, named exactly as in section 9 of the design, and the sets derived from them."""

from enum import StrEnum


class RunState(StrEnum):
    """Where a run is in its life. Only the run machine decides how one state leads to another."""

    QUEUED = "queued"
    READY = "ready"
    DISPATCHED = "dispatched"
    RUNNING = "running"
    RETRY_WAIT = "retry_wait"
    AWAITING_APPROVAL = "awaiting_approval"
    CANCELLING = "cancelling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


# A finished run is done with its work. Three of these are final; `failed` is finished but a
# replay can still take it back to `queued`.
FINISHED_STATES = frozenset(
    {RunState.SUCCEEDED, RunState.FAILED, RunState.REJECTED, RunState.CANCELLED}
)

# A run in one of these holds one of its workflow's run slots. Waiting for approval holds none.
IN_PROGRESS_STATES = frozenset(
    {
        RunState.READY,
        RunState.DISPATCHED,
        RunState.RUNNING,
        RunState.RETRY_WAIT,
        RunState.CANCELLING,
    }
)

# A run in one of these holds the slot of the node its segment starts at.
NODE_SLOT_STATES = frozenset({RunState.DISPATCHED, RunState.RUNNING, RunState.CANCELLING})
