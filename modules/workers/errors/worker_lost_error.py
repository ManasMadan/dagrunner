"""The error a segment fails with when its worker stopped heartbeating."""

from modules.workers.errors.base_error import WorkersError


class WorkerLost(WorkersError):
    """The worker running the segment stopped heartbeating, so it is presumed dead.

    The node did not fail by itself, so another attempt may well succeed: it is retryable.
    """

    type = "worker_lost"
    permanent = False

    def __init__(self, heartbeat_timeout_s: float) -> None:
        """Say how long the worker was silent."""
        super().__init__(f"the worker sent no heartbeat for over {heartbeat_timeout_s:g} s")
