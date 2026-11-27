"""The error raised when a run awaiting approval has no approval request."""

from core.types import RunId
from modules.runs.errors.base_error import RunsError


class AwaitingWithoutRequest(RunsError):
    """A run is `awaiting_approval` but `approval_request` is empty.

    Every `pause_for_approval` event stores the request, so this cannot happen without a bug;
    I raise rather than write an approval record with no node or payload. It is permanent:
    deciding again finds the same row.
    """

    type = "awaiting_without_request"
    permanent = True
    run_id: RunId

    def __init__(self, run_id: RunId) -> None:
        """Keep the run ID and say what is missing."""
        self.run_id = run_id
        super().__init__(f"run {run_id} is awaiting approval but has no approval request")
