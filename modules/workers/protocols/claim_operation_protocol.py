"""What the worker needs from the claim operation in `modules/runs`."""

from typing import Protocol

from core.types import RunId
from modules.runs import Run


class ClaimOperation(Protocol):
    """Claims a dispatched run for this worker's next segment (`ClaimRun`)."""

    def execute(self, run_id: RunId, worker_id: str, pool: str) -> Run | None:
        """Return the claimed run, or None when the message is stale."""
        ...
