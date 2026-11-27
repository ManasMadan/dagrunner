"""The scheduler job that records the segments of dead workers."""

from collections.abc import Callable


class DeadWorkerJob:
    """Every 5 s, fails the segments of workers that stopped heartbeating, via `ReapDeadWorkers`."""

    def __init__(self, reap: Callable[[], object], interval_s: float = 5.0) -> None:
        """Keep `ReapDeadWorkers.execute` and the interval."""
        self.name = "dead_workers"
        self.interval_s = interval_s
        self._reap = reap

    def run(self) -> None:
        """Record the dead workers' segments."""
        self._reap()
