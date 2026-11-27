"""The error recorded when a segment's child exits without leaving a report."""

from modules.workers.errors.base_error import WorkersError


class NoResult(WorkersError):
    """The child exited on its own and left no report (a crash, a fault point, an import error).

    It is retryable: the next segment resumes from the last checkpoint.
    """

    type = "no_result"
    permanent = False
    returncode: int

    def __init__(self, returncode: int) -> None:
        """Keep the exit code and say it."""
        self.returncode = returncode
        super().__init__(f"the segment process exited with code {returncode} and left no report")
