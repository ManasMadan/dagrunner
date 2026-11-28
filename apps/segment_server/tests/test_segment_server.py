"""Real segments forked from the real segment server, on a real Postgres."""

import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Generator
from pathlib import Path

import pytest

from apps.segment.tests.test_segment_main import (
    ORPHAN_GONE_S,
    TRACEPARENT,
    alive,
    child_env,
    wait_until,
)
from core.types import RunId
from modules.runs import Finished
from modules.workers.services.preloaded_launcher import PreloadedLauncher
from modules.workers.services.segment_report_file import read_report
from modules.workers.tests.segments import UowFactory, claimed, current, register
from modules.workflows import discover_workflows
from tests.support.collector import Collector

pytestmark = pytest.mark.integration

SERVER = (sys.executable, "-m", "apps.segment_server.main")
# Plays a worker: starts segment 1 of the run named first, reporting to the file named second.
WORKER = f"""
import os, sys, time
from pathlib import Path
from core.types import RunId
from uuid import UUID
from modules.workers.services.preloaded_launcher import PreloadedLauncher
launcher = PreloadedLauncher({SERVER!r}, dict(os.environ))
launcher.start(RunId(UUID(sys.argv[1])), 1, "1c0.5m", Path(sys.argv[2]), None)
time.sleep(600)
"""
# The old cost of a segment's start was about 3 s of imports alone; a whole short segment
# forked from a warm server must finish in well under that.
WARM_SEGMENT_S = 1.0


@pytest.fixture(autouse=True)
def samples() -> None:
    """Import the sample workflows here too, so their snapshots can be built in the test."""
    discover_workflows("tests.support.managers")


@pytest.fixture
def launchers() -> Generator[list[PreloadedLauncher]]:
    """Launchers a test opens, closed after it."""
    opened: list[PreloadedLauncher] = []
    yield opened
    for launcher in opened:
        launcher.close()


def launcher_for(
    opened: list[PreloadedLauncher], env: dict[str, str] | None = None
) -> PreloadedLauncher:
    """A launcher on the real segment server, with the environment a worker would give it."""
    launcher = PreloadedLauncher(SERVER, env or {})
    opened.append(launcher)
    return launcher


def run_to_end(launcher: PreloadedLauncher, run_id: RunId, report: Path) -> int:
    """Start segment 1 of the run and wait for its exit code."""
    child = launcher.start(run_id, 1, "1c0.5m", report, TRACEPARENT)
    wait_until(lambda: child.poll() is not None)
    returncode = child.poll()
    assert returncode is not None
    return returncode


def test_a_forked_segment_writes_its_report(
    db_url: str, uow_factory: UowFactory, tmp_path: Path, launchers: list[PreloadedLauncher]
) -> None:
    """The child runs the graph, exits 0 and leaves a report that reads back as Finished."""
    launcher = launcher_for(launchers, child_env(db_url))
    run = claimed(uow_factory, register(uow_factory, "linear"), {"ran": []})
    report = tmp_path / "report.json"
    assert run_to_end(launcher, run.id, report) == 0
    assert read_report(report) == Finished({"ran": ["a", "b", "c"]})


def test_a_warm_server_starts_a_segment_well_under_the_old_cost(
    db_url: str, uow_factory: UowFactory, tmp_path: Path, launchers: list[PreloadedLauncher]
) -> None:
    """After one segment has warmed the server, a whole short segment takes under a second."""
    launcher = launcher_for(launchers, child_env(db_url))
    first = claimed(uow_factory, register(uow_factory, "linear"), {"ran": []})
    assert run_to_end(launcher, first.id, tmp_path / "first.json") == 0
    second = claimed(uow_factory, register(uow_factory, "linear"), {"ran": []})
    started = time.monotonic()
    assert run_to_end(launcher, second.id, tmp_path / "second.json") == 0
    assert time.monotonic() - started < WARM_SEGMENT_S


def test_a_fault_point_exit_code_comes_back(
    db_url: str, uow_factory: UowFactory, tmp_path: Path, launchers: list[PreloadedLauncher]
) -> None:
    """A listed fault point ends the forked child with 70 and no report, as it ends a fresh one."""
    launcher = launcher_for(launchers, child_env(db_url, "faulty.send:after_send@1"))
    run = claimed(uow_factory, register(uow_factory, "faulty"), {"ran": []})
    report = tmp_path / "report.json"
    assert run_to_end(launcher, run.id, report) == 70
    assert not report.exists()


def test_a_forked_segment_exports_its_telemetry_as_it_exits(
    db_url: str,
    uow_factory: UowFactory,
    tmp_path: Path,
    launchers: list[PreloadedLauncher],
    collector: Collector,
) -> None:
    """Telemetry is set up in the child, and its exit handlers flush the spans, metrics and logs."""
    env = child_env(db_url) | {"OTEL_EXPORTER_OTLP_ENDPOINT": collector.url}
    launcher = launcher_for(launchers, env)
    run = claimed(uow_factory, register(uow_factory, "linear"), {"ran": []})
    assert run_to_end(launcher, run.id, tmp_path / "report.json") == 0
    assert {"/v1/traces", "/v1/metrics", "/v1/logs"} <= collector.paths


def test_the_child_ends_itself_when_the_worker_is_gone(
    db_url: str, uow_factory: UowFactory, tmp_path: Path
) -> None:
    """Killing the worker ends its server at once, and the orphaned child within seconds.

    A wrapper process plays the worker and is killed mid-segment. Its server reads the end of
    the pipe and leaves, and the child's parent watch sees its parent gone.
    """
    run = claimed(uow_factory, register(uow_factory, "slow"), {"ran": [], "wait_s": 60.0})
    report = tmp_path / "report.json"
    wrapper = subprocess.Popen(
        [sys.executable, "-c", WORKER, str(run.id), str(report)], env=child_env(db_url)
    )
    segment: int | None = None
    try:
        wait_until(lambda: current(uow_factory, run.id).current_nodes == ("wait",))
        [server] = _children(wrapper.pid)
        [child] = _children(server)
        segment = child
        wrapper.kill()
        wrapper.wait()
        wait_until(lambda: not alive(server), ORPHAN_GONE_S)
        wait_until(lambda: not alive(child), ORPHAN_GONE_S)
    finally:
        wrapper.kill()
        wrapper.wait()
        if segment is not None and alive(segment):
            os.killpg(segment, signal.SIGKILL)
    assert not report.exists()


def _children(pid: int) -> list[int]:
    """The PIDs of the processes whose parent is `pid`."""
    pgrep = shutil.which("pgrep")
    assert pgrep is not None
    done = subprocess.run([pgrep, "-P", str(pid)], capture_output=True, text=True, check=False)
    return [int(child) for child in done.stdout.split()]
