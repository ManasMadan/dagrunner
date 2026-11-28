"""The scheduler app: its jobs, its loop, the real process and what it imports."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from apps.platform import Platform
from apps.scheduler.main import build_jobs, serve
from core.process import HealthFile
from modules.runs import Run, RunEvent, RunState
from tests.support.platform import SAMPLE_MANAGERS, fake_clock
from tests.support.run_states import RunStates

ROOT = Path(__file__).resolve().parents[3]
WAIT_S = 60.0
STOP_S = 30.0


class SendSigterm:
    """A job that sends this process SIGTERM, as `docker stop` would."""

    name = "sigterm"
    interval_s = 1.0

    def run(self) -> None:
        """Send SIGTERM to this process; it is handled before this returns."""
        signal.raise_signal(signal.SIGTERM)


@pytest.fixture
def restore_sigterm() -> Iterator[None]:
    """Put back whatever handled SIGTERM before the test."""
    before = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, before)


@pytest.mark.integration
def test_the_scheduler_runs_the_six_jobs_at_their_intervals(platform: Platform) -> None:
    """The jobs of spec section 11, each at its interval, built from the platform."""
    assert [(job.name, job.interval_s) for job in build_jobs(platform)] == [
        ("backup_admit_dispatch", 1.0),
        ("due_retries", 1.0),
        ("dead_workers", 5.0),
        ("cron", 5.0),
        ("republish", 15.0),
        ("dead_letters", 5.0),
    ]


@pytest.mark.usefixtures("restore_sigterm")
def test_sigterm_stops_the_scheduler_and_it_touches_the_health_file(tmp_path: Path) -> None:
    """`serve` runs the loop until SIGTERM, touching the health file as it goes."""
    health = tmp_path / "health"
    serve([SendSigterm()], health, 60)
    assert health.exists()


@pytest.mark.usefixtures("restore_sigterm")
def test_the_scheduler_serves_without_a_health_file() -> None:
    """With no health file configured, the loop still runs until SIGTERM."""
    serve([SendSigterm()], None, 60)


def test_a_scheduler_stuck_in_a_job_exits_with_1(tmp_path: Path) -> None:
    """A job that never returns stops the loop; the process exits 1 for Compose to restart it."""
    script = (
        "import time\n"
        "from pathlib import Path\n"
        "from apps.scheduler.main import serve\n"
        "class Stuck:\n"
        "    name = 'stuck'\n"
        "    interval_s = 1.0\n"
        "    def run(self):\n"
        "        time.sleep(60)\n"
        f"serve([Stuck()], Path({str(tmp_path / 'alive')!r}), 0.5)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=os.environ,
        capture_output=True,
        text=True,
        check=False,
        timeout=STOP_S,
    )
    assert (done.returncode, "loop_stalled" in done.stdout) == (1, True)


def read(platform: Platform, run: Run) -> Run:
    """The run as it is now."""
    with platform.uow_factory() as uow:
        found = uow.runs.get(run.id)
    assert found is not None
    return found


@pytest.mark.integration
def test_the_scheduler_process_dispatches_a_due_retry_and_stops_on_sigterm(
    platform: Platform, tmp_path: Path
) -> None:
    """`python -m apps.scheduler.main` makes a due retry ready and dispatches it, then stops.

    The run's retry time is on the test's fake clock, which is behind the real one the process
    reads, so the retry is due as soon as the process starts.
    """
    clock = fake_clock(platform)
    runs = RunStates(platform.uow_factory, platform.transitioner, clock)
    waiting = runs.fire(runs.running(), RunEvent.SCHEDULE_RETRY, {"retry_at": clock.now()})
    queued = platform.producer.depth("runs.1c0.5m")
    health = tmp_path / "health"
    settings = platform.settings
    env = os.environ | {
        "DATABASE_URL": settings.database_url.get_secret_value(),
        "RABBITMQ_URL": settings.rabbitmq_url.get_secret_value(),
        "MANAGERS_PACKAGE": SAMPLE_MANAGERS,
        "WORKFLOWS_DIR": str(settings.workflows_dir),
        "FAULTS": "",
        "HEALTH_FILE": str(health),
        # A developer's `.env` may name a collector; this scheduler exports nowhere.
        "OTEL_EXPORTER_OTLP_ENDPOINT": "",
    }
    process = subprocess.Popen([sys.executable, "-m", "apps.scheduler.main"], env=env, cwd=ROOT)
    try:
        deadline = time.monotonic() + WAIT_S
        # The loop touches its health file once a round's jobs are done, a moment after the
        # due-retries job has dispatched the run, so the test waits for both.
        while not (
            read(platform, waiting).state is RunState.DISPATCHED
            and HealthFile(health).is_fresh(5.0)
        ):
            assert process.poll() is None, "the scheduler exited early"
            assert time.monotonic() < deadline, f"the run is still {read(platform, waiting).state}"
            time.sleep(0.2)
        assert platform.producer.depth("runs.1c0.5m") >= queued + 1
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=STOP_S) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=STOP_S)


def test_the_scheduler_never_imports_workflow_code() -> None:
    """Importing the scheduler app loads no manager, so it never runs workflow code."""
    script = (
        "import sys, apps.scheduler.main; "
        "print(sorted(m for m in sys.modules if m.split('.')[0] == 'managers'))"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"
