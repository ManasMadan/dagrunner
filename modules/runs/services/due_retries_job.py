"""The scheduler job that wakes runs whose retry time has come."""

from collections.abc import Callable


class DueRetriesJob:
    """Every second, makes the due `retry_wait` runs ready through `RetryDueRuns`."""

    def __init__(self, retry_due: Callable[[], object], interval_s: float = 1.0) -> None:
        """Keep `RetryDueRuns.execute` and the interval."""
        self.name = "due_retries"
        self.interval_s = interval_s
        self._retry_due = retry_due

    def run(self) -> None:
        """Wake the due runs."""
        self._retry_due()
