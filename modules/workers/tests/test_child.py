"""Starting a segment's child process in its own group, and stopping the whole group."""

import os
import sys
from pathlib import Path

from apps.segment.tests.test_segment_main import alive, wait_until
from core.types import new_run_id
from modules.workers.services.subprocess_launcher import SubprocessLauncher

GONE_S = 5.0


def launch(tmp_path: Path, script: str) -> tuple[SubprocessLauncher, Path]:
    """A launcher whose command runs `script` with the segment's arguments after it."""
    launcher = SubprocessLauncher([sys.executable, "-c", script], dict(os.environ))
    return launcher, tmp_path / "report.json"


def test_the_child_gets_the_segment_arguments_and_its_parent_pid(tmp_path: Path) -> None:
    """The command line carries the run, segment, pool, report file, parent PID and traceparent."""
    out = tmp_path / "argv"
    script = (
        "import os, sys; from pathlib import Path; "
        f"Path({str(out)!r}).write_text(' '.join([*sys.argv[1:], os.environ['TRACEPARENT']]))"
    )
    launcher, report = launch(tmp_path, script)
    run_id = new_run_id()
    child = launcher.start(run_id, 3, "2c2m", report, "00-abc-def-01")
    wait_until(lambda: child.poll() is not None)
    assert child.poll() == 0
    assert out.read_text().split() == [
        "--run-id",
        str(run_id),
        "--segment",
        "3",
        "--pool",
        "2c2m",
        "--report-file",
        str(report),
        "--parent-pid",
        str(os.getpid()),
        "00-abc-def-01",
    ]


def test_killing_a_child_leaves_no_process_of_its_group_behind(tmp_path: Path) -> None:
    """kill() signals the whole group, so the child's own children go with it."""
    pid_file = tmp_path / "grandchild.pid"
    launcher = SubprocessLauncher(
        [sys.executable, "-m", "modules.workers.tests.group_child", str(pid_file), "plain"],
        dict(os.environ),
    )
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    wait_until(lambda: pid_file.exists() and pid_file.read_text() != "")
    grandchild = int(pid_file.read_text())
    child.kill()
    wait_until(lambda: child.poll() is not None, GONE_S)
    assert child.poll() == -9
    wait_until(lambda: not alive(grandchild), GONE_S)


def test_terminate_asks_the_group_to_stop(tmp_path: Path) -> None:
    """terminate() sends SIGTERM to the group."""
    launcher, report = launch(tmp_path, "import time; time.sleep(600)")
    child = launcher.start(new_run_id(), 1, "1c0.5m", report, None)
    child.terminate()
    wait_until(lambda: child.poll() is not None, GONE_S)
    assert child.poll() == -15


def test_stopping_a_child_that_already_exited_does_nothing(tmp_path: Path) -> None:
    """Once the child is reaped its group may be gone, so there is nothing left to signal."""
    launcher, report = launch(tmp_path, "pass")
    child = launcher.start(new_run_id(), 1, "1c0.5m", report, None)
    wait_until(lambda: child.poll() is not None)
    child.terminate()
    child.kill()
    assert child.poll() == 0


def test_a_process_the_child_left_behind_is_still_stopped(tmp_path: Path) -> None:
    """The group is signalled even after its leader is reaped, so a straggler still goes.

    The grandchild ignores SIGTERM: terminate ends the child, polling reaps it, and the kill
    that follows must still reach the grandchild through the group.
    """
    pid_file = tmp_path / "grandchild.pid"
    command = [sys.executable, "-m", "modules.workers.tests.group_child", str(pid_file)]
    launcher = SubprocessLauncher([*command, "ignore_term"], dict(os.environ))
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    wait_until(lambda: pid_file.exists() and pid_file.read_text() != "")
    grandchild = int(pid_file.read_text())
    child.terminate()
    wait_until(lambda: child.poll() is not None, GONE_S)
    assert child.poll() == -15
    assert alive(grandchild)
    child.kill()
    wait_until(lambda: not alive(grandchild), GONE_S)
