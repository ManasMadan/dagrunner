"""The scheduler job that fires the due schedule entries."""

from collections.abc import Callable


class CronJob:
    """Every 5 s, fires the due schedule entries through `FireSchedules`."""

    def __init__(self, fire: Callable[[], object], interval_s: float = 5.0) -> None:
        """Keep `FireSchedules.execute` and the interval."""
        self.name = "cron"
        self.interval_s = interval_s
        self._fire = fire

    def run(self) -> None:
        """Fire the due entries."""
        self._fire()
