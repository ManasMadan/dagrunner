"""The error raised when a dispatched run has no dispatch time."""

from core.types import RunId
from modules.runs.errors.base_error import RunsError


class DispatchedWithoutTime(RunsError):
    """A run is `dispatched` but `dispatched_at` is empty.

    Every `dispatch` event sets it, so this cannot happen without a bug; I raise rather than
    leave the queue wait out. It is permanent: claiming again finds the same row.
    """

    type = "dispatched_without_time"
    permanent = True
    run_id: RunId

    def __init__(self, run_id: RunId) -> None:
        """Keep the run ID and say what is missing."""
        self.run_id = run_id
        super().__init__(f"run {run_id} is dispatched but has no dispatch time")
