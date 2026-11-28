"""Real worker processes carrying runs end to end, on Postgres and RabbitMQ."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest

from apps.platform import Platform
from core.types import TenantId
from modules.runs import Run, RunState, SubmitRequest
from tests.support.platform import SAMPLE_MANAGERS

pytestmark = pytest.mark.integration

RUN_DONE_S = 90.0
WORKER_STOP_S = 30.0


def submit(platform: Platform, workflow: str) -> Run:
    """Submit a run of `workflow`; it is admitted and dispatched at once."""
    request = SubmitRequest(workflow, None, TenantId("a"), {"ran": []}, None, None)
    return platform.submit.execute(request).run


def read(platform: Platform, run: Run) -> Run:
    """The run as it is now."""
    with platform.uow_factory() as uow:
        found = uow.runs.get(run.id)
    assert found is not None
    return found


def events(platform: Platform, run: Run) -> list[str]:
    """The names of the events fired on the run, oldest first."""
    with platform.uow_factory() as uow:
        return [change.event.value for change in uow.history.for_run(run.id)]


def wait_for(platform: Platform, run: Run, state: RunState) -> Run:
    """Poll the run until it reaches `state`, failing the test after a while."""
    deadline = time.monotonic() + RUN_DONE_S
    while (now := read(platform, run)).state is not state:
        assert time.monotonic() < deadline, f"the run is still {now.state}"
        time.sleep(0.2)
    return now


@contextmanager
def workers(
    platform: Platform, folder: Path, *pools: str, launcher: str = "preloaded"
) -> Generator[None]:
    """Run `python -m apps.worker.main` for each pool, then stop each with SIGTERM.

    Each must exit 0 once it has handed back what it held, and must have kept its health file.
    """
    settings = platform.settings
    started: list[tuple[subprocess.Popen[bytes], Path]] = []
    for pool in pools:
        health = folder / f"health-{pool}"
        env = os.environ | {
            "DATABASE_URL": settings.database_url.get_secret_value(),
            "RABBITMQ_URL": settings.rabbitmq_url.get_secret_value(),
            "POOL": pool,
            "SEGMENT_LAUNCHER": launcher,
            "MANAGERS_PACKAGE": SAMPLE_MANAGERS,
            "FAULTS": "",
            "HEALTH_FILE": str(health),
            # A developer's `.env` may name a collector; these workers export nowhere.
            "OTEL_EXPORTER_OTLP_ENDPOINT": "",
        }
        process = subprocess.Popen([sys.executable, "-m", "apps.worker.main"], env=env)
        started.append((process, health))
    try:
        yield
        for process, _ in started:
            process.send_signal(signal.SIGTERM)
        codes = [process.wait(timeout=WORKER_STOP_S) for process, _ in started]
    finally:
        # A failed test or a worker that does not stop must not leave processes behind.
        for process, _ in started:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=WORKER_STOP_S)
    assert codes == [0] * len(pools)
    assert all(health.exists() for _, health in started)


@pytest.mark.parametrize("launcher", ["preloaded", "subprocess"])
def test_two_workers_carry_a_run_across_two_pools(
    platform: Platform, tmp_path: Path, launcher: str
) -> None:
    """split on 1c0.5m, heavy on 2c2m, publish on 1c0.5m: three segments, two hand-offs.

    Both ways of starting a segment carry it: forked from a segment server, or a fresh Python.
    """
    run = submit(platform, "two_pools")
    with workers(platform, tmp_path, "1c0.5m", "2c2m", launcher=launcher):
        done = wait_for(platform, run, RunState.SUCCEEDED)
    assert events(platform, run) == [
        "admit",
        "dispatch",
        "claim",
        "hand_off",
        "dispatch",
        "claim",
        "hand_off",
        "dispatch",
        "claim",
        "succeed",
    ]
    assert done.result == {"ran": ["split", "heavy", "publish"]}
