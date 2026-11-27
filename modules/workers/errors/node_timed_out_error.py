"""The error recorded when a node ran past its timeout and the worker stopped it."""

from modules.workers.errors.base_error import WorkersError


class NodeTimedOut(WorkersError):
    """A node ran longer than its `timeout_s`, so the worker stopped the child. It is retryable."""

    type = "timeout"
    permanent = False

    def __init__(self) -> None:
        """Say what happened."""
        super().__init__("a node ran past its timeout and the segment process was stopped")
