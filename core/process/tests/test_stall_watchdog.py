"""The stall watchdog: a process whose loop stops touching its health file exits with 1."""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from core.process import HealthFile, ShutdownFlag, StallWatchdog

ROOT = Path(__file__).resolve().parents[3]
WAIT_S = 5.0


def eventually(condition: Callable[[], bool]) -> bool:
    """Whether `condition` holds within a few seconds."""
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def watch(path: Path, shutdown: ShutdownFlag) -> list[int]:
    """Start a watchdog on `path` with a 0.2 s limit; return the exit codes it asks for."""
    codes: list[int] = []
    StallWatchdog(HealthFile(path), 0.2, shutdown, codes.append, check_interval_s=0.02).start()
    return codes


def test_a_loop_that_stops_touching_its_file_ends_the_process_with_1(tmp_path: Path) -> None:
    """Nothing touches the file after the start, so once it is stale the watchdog exits 1."""
    codes = watch(tmp_path / "alive", ShutdownFlag())
    assert eventually(lambda: codes == [1])


def test_a_loop_that_keeps_touching_its_file_is_left_alone(tmp_path: Path) -> None:
    """The start touches the file and the loop keeps it fresh, so no exit is asked for."""
    health = HealthFile(tmp_path / "alive")
    codes = watch(tmp_path / "alive", ShutdownFlag())
    for _ in range(30):
        health.touch()
        time.sleep(0.02)
    assert codes == []


def test_the_watchdog_stands_down_once_a_shutdown_is_asked_for(tmp_path: Path) -> None:
    """A process stopping on SIGTERM may stop touching its file; it still exits on its own."""
    shutdown = ShutdownFlag()
    codes = watch(tmp_path / "alive", shutdown)
    shutdown.set()
    time.sleep(0.5)
    assert codes == []


def test_a_stuck_main_thread_ends_the_real_process(tmp_path: Path) -> None:
    """With `os._exit`, a process whose main thread is stuck in a call exits with code 1."""
    script = (
        "import os, time\n"
        "from pathlib import Path\n"
        "from core.process import HealthFile, ShutdownFlag, StallWatchdog\n"
        f"health = HealthFile(Path({str(tmp_path / 'alive')!r}))\n"
        "StallWatchdog(health, 0.3, ShutdownFlag(), os._exit, check_interval_s=0.05).start()\n"
        "time.sleep(60)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=os.environ,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert (done.returncode, "loop_stalled" in done.stdout) == (1, True)
