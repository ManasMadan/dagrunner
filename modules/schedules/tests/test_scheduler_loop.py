"""The scheduler loop on a fake monotonic clock, with jobs that record when they ran."""

from pathlib import Path

from structlog.testing import capture_logs

from core.process import HealthFile, ShutdownFlag
from modules.schedules.services.scheduler_loop import SchedulerLoop


class FakeMonotonic:
    """A monotonic clock, in seconds, that moves only when the loop sleeps."""

    def __init__(self) -> None:
        """Start at an arbitrary point, as `time.monotonic` does."""
        self.now_s = 1000.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        """Return the current fake reading."""
        return self.now_s

    def sleep(self, seconds: float) -> None:
        """Sleep by moving the reading on."""
        self.slept.append(seconds)
        self.now_s += seconds


class RecordingJob:
    """A job that notes the reading of each run, and raises when told to."""

    def __init__(
        self, name: str, interval_s: float, clock: FakeMonotonic, fail: bool = False
    ) -> None:
        """Run every `interval_s`; raise on every run when `fail` is set."""
        self.name = name
        self.interval_s = interval_s
        self._clock = clock
        self._fail = fail
        self.ran: list[float] = []

    def run(self) -> None:
        """Note the reading, then raise if told to."""
        self.ran.append(self._clock())
        if self._fail:
            raise RuntimeError(f"{self.name} broke")


class StopAfter:
    """A job that sets the shutdown flag the first time it runs."""

    def __init__(self, shutdown: ShutdownFlag) -> None:
        """Set `shutdown` when run."""
        self.name = "stop"
        self.interval_s = 1.0
        self._shutdown = shutdown

    def run(self) -> None:
        """Ask the loop to stop."""
        self._shutdown.set()


def loop_for(seconds: float, loop: SchedulerLoop, clock: FakeMonotonic) -> None:
    """Tick the loop, a fifth of a second apart, until `seconds` of fake time have passed."""
    end = clock() + seconds
    for _ in range(round(seconds / 0.2)):
        loop.tick()
        clock.sleep(0.2)
    assert clock() >= end - 1e-6


def test_the_loop_runs_each_job_at_its_interval() -> None:
    """Over 5 fake seconds the 1 s jobs run 5 times and the 5 s job once, starting at once."""
    clock = FakeMonotonic()
    fast, other, slow = (
        RecordingJob("fast", 1.0, clock),
        RecordingJob("other", 1.0, clock),
        RecordingJob("slow", 5.0, clock),
    )
    loop = SchedulerLoop([fast, other, slow], clock.sleep, ShutdownFlag(), None, monotonic=clock)
    loop_for(5.0, loop, clock)
    assert [round(t - 1000.0, 6) for t in fast.ran] == [0.0, 1.0, 2.0, 3.0, 4.0]
    assert (len(other.ran), slow.ran) == (5, [1000.0])


def test_a_job_that_raises_is_logged_and_the_others_still_run() -> None:
    """A failing job is logged and waits its interval; the jobs after it run on time."""
    clock = FakeMonotonic()
    broken, fine = RecordingJob("broken", 1.0, clock, fail=True), RecordingJob("fine", 1.0, clock)
    loop = SchedulerLoop([broken, fine], clock.sleep, ShutdownFlag(), None, monotonic=clock)
    with capture_logs() as logs:
        loop_for(2.0, loop, clock)
    assert (len(broken.ran), len(fine.ran)) == (2, 2)
    assert [(e["event"], e["job"]) for e in logs] == [("job_failed", "broken")] * 2


def test_the_loop_stops_on_shutdown_and_touches_the_health_file(tmp_path: Path) -> None:
    """`run_forever` ticks, touches the health file and sleeps until the flag is set."""
    clock = FakeMonotonic()
    shutdown = ShutdownFlag()
    health = tmp_path / "health"
    loop = SchedulerLoop(
        [StopAfter(shutdown)], clock.sleep, shutdown, HealthFile(health), 0.5, monotonic=clock
    )
    loop.run_forever()
    assert (shutdown.is_set(), health.exists(), clock.slept) == (True, True, [0.5])


def test_the_loop_runs_without_a_health_file() -> None:
    """With no health file the loop still runs and stops, on the real monotonic clock."""
    shutdown = ShutdownFlag()
    slept: list[float] = []
    SchedulerLoop([StopAfter(shutdown)], slept.append, shutdown, None).run_forever()
    assert slept == [0.2]
