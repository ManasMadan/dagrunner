"""The error raised when a guarded update changed no row although the caller held its lock."""

from core.types import RunId
from modules.runs.errors.base_error import RunsError


class RunMovedUnderLock(RunsError):
    """An event on a run read `FOR UPDATE` changed no row.

    While the row is locked no other writer can move it, so this cannot happen without a bug;
    I raise rather than report a change that was not made. It is permanent: going again reads
    the same row.
    """

    type = "run_moved_under_lock"
    permanent = True
    run_id: RunId

    def __init__(self, run_id: RunId) -> None:
        """Keep the run ID and say what went wrong."""
        self.run_id = run_id
        super().__init__(f"run {run_id} did not change although its row was locked")
