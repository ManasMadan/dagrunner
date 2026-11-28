"""The error a worker raises when its segment server stops answering."""

from modules.workers.errors.base_error import WorkersError


class SegmentServerLost(WorkersError):
    """The segment server died or gave no answer in time, so the segment could not be started.

    The worker starts a new server for the next segment; the message goes back on the queue.
    """

    type = "segment_server_lost"
    permanent = False

    def __init__(self, why: str) -> None:
        """Say what went wrong."""
        super().__init__(f"the segment server is gone: {why}")
