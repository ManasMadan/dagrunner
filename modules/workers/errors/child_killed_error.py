"""The error recorded when a segment's child was killed by a signal nobody here sent."""

from modules.workers.errors.base_error import WorkersError


class ChildKilled(WorkersError):
    """The child died of a signal the worker did not send, and not for memory. It is retryable."""

    type = "killed"
    permanent = False
    returncode: int

    def __init__(self, returncode: int) -> None:
        """Keep the return code, the negated signal number, and say it."""
        self.returncode = returncode
        super().__init__(f"the segment process was killed by signal {-returncode}")
