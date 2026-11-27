"""What the worker needs from the heartbeat operation in `modules/runs`."""

from typing import Protocol

from core.types import RunId
from modules.runs import Heartbeat


class HeartbeatOperation(Protocol):
    """Stamps the run as alive and says whether this worker still owns it (`HeartbeatRun`)."""

    def execute(self, run_id: RunId, segment: int) -> Heartbeat:
        """Beat for `segment` of the run."""
        ...
