"""The segment process as a worker starts it: a real subprocess on a real Postgres."""

import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from core.types import RunId
from modules.runs import Finished
from modules.workers.services.parent_watch import ORPHAN_EXIT_CODE
from modules.workers.services.segment_report_file import read_report
from modules.workers.tests.segments import UowFactory, claimed, current, register, steps, take_over
from modules.workflows import discover_workflows

pytestmark = pytest.mark.integration

CHILD_TIMEOUT_S = 30.0
ORPHAN_GONE_S = 3.0
# Starts the segment process as its parent, writes its PID to a file, and waits to be killed.
WRAPPER = """
import os, subprocess, sys, time
from pathlib import Path
args = [*sys.argv[2:], "--parent-pid", str(os.getpid())]
child = subprocess.Popen([sys.executable, "-m", "apps.segment.main", *args])
Path(sys.argv[1]).write_text(str(child.pid))
time.sleep(600)
"""


def segment_args(run_id: RunId, report_file: Path) -> list[str]:
    """The command line a worker gives the segment process for segment 1 on 1c0.5m.

    It leaves out `--parent-pid`, which `run_segment` and the wrapper add.
    """
    return [
        "--run-id",
        str(run_id),
        "--segment",
        "1",
        "--pool",
        "1c0.5m",
        "--report-file",
        str(report_file),
    ]


def child_env(db_url: str, faults: str = "") -> dict[str, str]:
    """The environment of a segment process: the test database and the sample managers."""
    return os.environ | {
        "DATABASE_URL": db_url,
        "RABBITMQ_URL": "amqp://guest:guest@localhost:5672/%2F",
        "MANAGERS_PACKAGE": "tests.support.managers",
        "FAULTS": faults,
    }


def run_segment(
    db_url: str, args: list[str], faults: str = "", parent_pid: int | None = None
) -> int:
    """Run the segment process to its end and return its exit code; this test is its parent."""
    pid = os.getpid() if parent_pid is None else parent_pid
    done = subprocess.run(
        [sys.executable, "-m", "apps.segment.main", *args, "--parent-pid", str(pid)],
        env=child_env(db_url, faults),
        timeout=CHILD_TIMEOUT_S,
        check=False,
    )
    return done.returncode


@pytest.fixture(autouse=True)
def samples() -> None:
    """Import the sample workflows here too, so their snapshots can be built in the test."""
    discover_workflows("tests.support.managers")


def test_main_writes_the_report_file(db_url: str, uow_factory: UowFactory, tmp_path: Path) -> None:
    """The process exits 0 and leaves a report that reads back as Finished."""
    run = claimed(uow_factory, register(uow_factory, "linear"), {"ran": []})
    report_file = tmp_path / "report.json"
    assert run_segment(db_url, segment_args(run.id, report_file)) == 0
    assert read_report(report_file) == Finished({"ran": ["a", "b", "c"]})


def test_a_child_that_finds_the_run_taken_writes_no_report(
    db_url: str, uow_factory: UowFactory, tmp_path: Path
) -> None:
    """A run another worker owns ends the process cleanly with nothing to report."""
    run = claimed(uow_factory, register(uow_factory, "linear"), {"ran": []})
    take_over(uow_factory, run.id)
    report_file = tmp_path / "report.json"
    assert run_segment(db_url, segment_args(run.id, report_file)) == 0
    assert not report_file.exists()


def test_a_fault_point_ends_the_child_with_no_report(
    db_url: str, uow_factory: UowFactory, tmp_path: Path
) -> None:
    """A listed fault point exits 70 mid-node, before the node's finish is recorded."""
    run = claimed(uow_factory, register(uow_factory, "faulty"), {"ran": []})
    report_file = tmp_path / "report.json"
    code = run_segment(db_url, segment_args(run.id, report_file), "faulty.send:after_send@1")
    assert code == 70
    assert not report_file.exists()
    assert [s.node for s in steps(uow_factory, run.id)] == ["a"]


def test_a_fault_point_on_a_pool_thread_ends_the_child_too(
    db_url: str, uow_factory: UowFactory, tmp_path: Path
) -> None:
    """send runs beside b, on one of LangGraph's threads, and its fault still ends the process."""
    run = claimed(uow_factory, register(uow_factory, "faulty_fan"), {"ran": []})
    report_file = tmp_path / "report.json"
    code = run_segment(db_url, segment_args(run.id, report_file), "faulty_fan.send:after_send@1")
    assert code == 70
    assert not report_file.exists()


def test_a_child_whose_parent_died_before_it_started_exits_at_once(
    db_url: str, uow_factory: UowFactory, tmp_path: Path
) -> None:
    """The worker named on the command line is gone already, so the child never runs the graph."""
    run = claimed(uow_factory, register(uow_factory, "linear"), {"ran": []})
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait(timeout=CHILD_TIMEOUT_S)
    report_file = tmp_path / "report.json"
    code = run_segment(db_url, segment_args(run.id, report_file), parent_pid=gone.pid)
    assert code == ORPHAN_EXIT_CODE
    assert not report_file.exists()
    assert steps(uow_factory, run.id) == []


def test_the_child_exits_when_its_parent_dies(
    db_url: str, uow_factory: UowFactory, tmp_path: Path
) -> None:
    """Killing the process that started the child ends the child within a few seconds."""
    run = claimed(uow_factory, register(uow_factory, "slow"), {"ran": [], "wait_s": 60.0})
    pid_file = tmp_path / "child.pid"
    args = segment_args(run.id, tmp_path / "report.json")
    wrapper = subprocess.Popen(
        [sys.executable, "-c", WRAPPER, str(pid_file), *args], env=child_env(db_url)
    )
    child_pid: int | None = None
    try:
        wait_until(lambda: current(uow_factory, run.id).current_nodes == ("wait",))
        child_pid = int(pid_file.read_text())
        wrapper.kill()
        wrapper.wait(timeout=CHILD_TIMEOUT_S)
        wait_until(lambda: not alive(child_pid), ORPHAN_GONE_S)
    finally:
        wrapper.kill()
        wrapper.wait(timeout=CHILD_TIMEOUT_S)
        if child_pid is not None and alive(child_pid):
            os.kill(child_pid, signal.SIGKILL)
    assert not (tmp_path / "report.json").exists()


def wait_until(condition: Callable[[], bool], timeout_s: float = CHILD_TIMEOUT_S) -> None:
    """Poll `condition` until it holds, failing the test after `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, "the condition never held"
        time.sleep(0.05)


def alive(pid: int) -> bool:
    """Tell whether a process with this PID is still running.

    A zombie has exited and only waits for its new parent to reap it, which a container whose
    first process is not an init may never do, so it counts as gone.
    """
    ps = shutil.which("ps")
    assert ps is not None
    done = subprocess.run(
        [ps, "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    )
    state = done.stdout.strip()
    return bool(state) and not state.startswith("Z")
