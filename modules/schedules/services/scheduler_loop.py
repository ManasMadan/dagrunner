"""The scheduler's loop: run each job when its interval has passed."""

import time
from collections.abc import Callable, Sequence

from core.logging import setup_logger
from core.process import HealthFile, ShutdownFlag
from modules.schedules.protocols.job_protocol import Job

logger = setup_logger(__name__)


class SchedulerLoop:
    """Runs each job at its interval until the shutdown flag is set.

    Intervals are timed on a monotonic clock, so a change to the wall clock never makes a job
    run early or stall. Every job is due on the first tick. A job's next run is its interval
    after this one started, so a slow or failing job never makes the loop catch up in a burst.
    A job that raises is logged and the others still run: one broken job must not stop the rest.
    """

    def __init__(
        self,
        jobs: Sequence[Job],
        sleep: Callable[[float], object],
        shutdown: ShutdownFlag,
        health: HealthFile | None,
        tick_s: float = 0.2,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """Keep the jobs, the sleep, the shutdown flag, the health file and the monotonic clock."""
        self._jobs = tuple(jobs)
        self._sleep = sleep
        self._shutdown = shutdown
        self._health = health
        self._tick_s = tick_s
        self._monotonic = monotonic
        self._next_s: dict[int, float] = {}

    def tick(self) -> None:
        """Run every job whose time has come."""
        now_s = self._monotonic()
        for index, job in enumerate(self._jobs):
            if self._next_s.get(index, now_s) > now_s:
                continue
            self._next_s[index] = now_s + job.interval_s
            try:
                job.run()
            except Exception:
                logger.exception("job_failed", job=job.name)

    def run_forever(self) -> None:
        """Tick, touch the health file and sleep, until the shutdown flag is set."""
        while not self._shutdown.is_set():
            self.tick()
            if self._health is not None:
                self._health.touch()
            self._sleep(self._tick_s)
