"""Forking segments from a segment server: the child contract, and a server that dies or hangs."""

import os
import signal
import sys
import threading
from collections.abc import Generator
from pathlib import Path

import pytest

from apps.segment.tests.test_segment_main import alive, wait_until
from core.types import new_run_id
from modules.workers.errors.fork_unsafe_error import ForkUnsafe
from modules.workers.errors.segment_server_lost_error import SegmentServerLost
from modules.workers.schemas.start_segment_request import StartSegmentRequest
from modules.workers.services.fork_server import serve_forks
from modules.workers.services.preloaded_launcher import PreloadedLauncher

GONE_S = 5.0
STUB = (sys.executable, "-m", "modules.workers.tests.stub_segment_server")
SLEEP = "import time; time.sleep(600)"
# Writes its arguments, its parent's PID and its trace variable beside the report file.
RECORD = """
import os, sys
from pathlib import Path
Path(sys.argv[sys.argv.index("--report-file") + 1]).with_name("seen").write_text(
    " ".join([*sys.argv[1:], str(os.getppid()), os.environ.get("TRACEPARENT", "-")])
)
"""


@pytest.fixture
def opened() -> Generator[list[PreloadedLauncher]]:
    """Launchers a test opens, closed after it."""
    launchers: list[PreloadedLauncher] = []
    yield launchers
    for launcher in launchers:
        launcher.close()


def stub(tmp_path: Path, opened: list[PreloadedLauncher], script: str) -> PreloadedLauncher:
    """A launcher whose server's children run `script`."""
    path = tmp_path / "script.py"
    path.write_text(script)
    launcher = PreloadedLauncher([*STUB, str(path)], dict(os.environ))
    opened.append(launcher)
    return launcher


def test_the_child_gets_the_segment_arguments_and_the_servers_pid(
    tmp_path: Path, opened: list[PreloadedLauncher]
) -> None:
    """The child sees the worker's arguments, `--parent-pid` naming its server, and the trace."""
    launcher = stub(tmp_path, opened, RECORD)
    run_id = new_run_id()
    report = tmp_path / "report.json"
    child = launcher.start(run_id, 3, "2c2m", report, "00-abc-def-01")
    wait_until(lambda: child.poll() is not None)
    assert child.poll() == 0
    *args, parent, trace = (tmp_path / "seen").read_text().split()
    assert args == [
        "--run-id",
        str(run_id),
        "--segment",
        "3",
        "--pool",
        "2c2m",
        "--report-file",
        str(report),
        "--parent-pid",
        parent,
    ]
    assert int(parent) != os.getpid()
    assert trace == "00-abc-def-01"


def test_a_child_without_a_trace_gets_no_trace_variable(
    tmp_path: Path, opened: list[PreloadedLauncher]
) -> None:
    """A trace set in the server's environment is not handed on to a child that has none."""
    path = tmp_path / "script.py"
    path.write_text(RECORD)
    env = os.environ | {"TRACEPARENT": "00-old-old-01"}
    launcher = PreloadedLauncher([*STUB, str(path)], env)
    opened.append(launcher)
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    wait_until(lambda: child.poll() is not None)
    assert (tmp_path / "seen").read_text().split()[-1] == "-"


def test_the_childs_exit_code_comes_back_through_the_server(
    tmp_path: Path, opened: list[PreloadedLauncher]
) -> None:
    """An `os._exit` code, the way fault points and the parent watch end a child, is kept."""
    launcher = stub(tmp_path, opened, "import os; os._exit(70)")
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    wait_until(lambda: child.poll() is not None)
    assert child.poll() == 70


def test_killing_a_child_leaves_no_process_of_its_group_behind(
    tmp_path: Path, opened: list[PreloadedLauncher]
) -> None:
    """kill() signals the whole group, so the child's own children go with it."""
    pid_file = tmp_path / "grandchild.pid"
    script = (
        "import runpy, sys; "
        f"sys.argv[1:1] = [{str(pid_file)!r}, 'plain']; "
        "runpy.run_module('modules.workers.tests.group_child', run_name='__main__')"
    )
    launcher = stub(tmp_path, opened, script)
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    wait_until(lambda: pid_file.exists() and pid_file.read_text() != "")
    grandchild = int(pid_file.read_text())
    child.kill()
    wait_until(lambda: child.poll() is not None, GONE_S)
    assert child.poll() == -9
    wait_until(lambda: not alive(grandchild), GONE_S)


def test_terminate_asks_the_group_to_stop(tmp_path: Path, opened: list[PreloadedLauncher]) -> None:
    """terminate() sends SIGTERM to the group, at once: the child leads it before start returns."""
    launcher = stub(tmp_path, opened, SLEEP)
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    child.terminate()
    wait_until(lambda: child.poll() is not None, GONE_S)
    assert child.poll() == -15


def test_stopping_a_child_that_already_exited_does_nothing(
    tmp_path: Path, opened: list[PreloadedLauncher]
) -> None:
    """Once the server has reaped the child, there is nothing left to signal."""
    launcher = stub(tmp_path, opened, "pass")
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    wait_until(lambda: child.poll() is not None)
    child.terminate()
    child.kill()
    assert child.poll() == 0


def test_a_server_that_dies_mid_segment_kills_the_child_and_is_replaced(
    tmp_path: Path, opened: list[PreloadedLauncher], capsys: pytest.CaptureFixture[str]
) -> None:
    """The running child counts as killed, its group goes, and the next segment gets a new one."""
    pids = tmp_path / "pids"
    script = (
        f"import os; open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{os.getppid()}}'); {SLEEP}"
    )
    launcher = stub(tmp_path, opened, script)
    child = launcher.start(new_run_id(), 1, "1c0.5m", tmp_path / "report.json", None)
    wait_until(lambda: pids.exists() and pids.read_text() != "")
    child_pid, server_pid = (int(pid) for pid in pids.read_text().split())
    os.kill(server_pid, signal.SIGKILL)
    wait_until(lambda: not alive(server_pid), GONE_S)
    assert child.poll() == -9
    wait_until(lambda: not alive(child_pid), GONE_S)
    assert "segment_server_lost" in capsys.readouterr().out
    again = launcher.start(new_run_id(), 2, "1c0.5m", tmp_path / "report.json", None)
    again.kill()
    wait_until(lambda: again.poll() is not None, GONE_S)
    assert again.poll() == -9
    assert "segment_server_restarted" in capsys.readouterr().out


def test_a_new_server_that_fails_to_start_is_tried_again_without_leaking(
    tmp_path: Path, opened: list[PreloadedLauncher]
) -> None:
    """A dead server whose replacement fails once: that start raises, the next one works.

    The failed replacement's pipes are closed, and the dead server's are closed once only, so
    no descriptor leaks and none the worker reused since is closed under it.
    """
    flag = tmp_path / "fail-once"
    server_pid_file = tmp_path / "server.pid"
    script = tmp_path / "script.py"
    script.write_text(f"import os; open({str(server_pid_file)!r}, 'w').write(str(os.getppid()))")
    code = f"""
import os, runpy, sys
if os.path.exists({str(flag)!r}):
    os.remove({str(flag)!r})
    sys.exit(1)
sys.argv = ["stub", {str(script)!r}, *sys.argv[1:]]
runpy.run_module("modules.workers.tests.stub_segment_server", run_name="__main__")
"""
    launcher = PreloadedLauncher([sys.executable, "-c", code], dict(os.environ))
    opened.append(launcher)
    report = tmp_path / "report.json"
    first = launcher.start(new_run_id(), 1, "1c0.5m", report, None)
    wait_until(lambda: first.poll() is not None)
    server_pid = int(server_pid_file.read_text())
    os.kill(server_pid, signal.SIGKILL)
    wait_until(lambda: not alive(server_pid), GONE_S)
    descriptors = len(os.listdir("/dev/fd"))
    flag.write_text("")
    with pytest.raises(SegmentServerLost, match="it closed its pipe"):
        launcher.start(new_run_id(), 2, "1c0.5m", report, None)
    assert len(os.listdir("/dev/fd")) == descriptors
    again = launcher.start(new_run_id(), 3, "1c0.5m", report, None)
    wait_until(lambda: again.poll() is not None)
    assert again.poll() == 0
    assert len(os.listdir("/dev/fd")) == descriptors


def test_a_server_that_closes_its_pipe_before_it_is_ready_raises() -> None:
    """The end of the pipe instead of the ready line is a lost server, and it is killed."""
    code = f"import os, sys; os.close(int(sys.argv[2])); {SLEEP}"
    with pytest.raises(SegmentServerLost, match="it closed its pipe"):
        PreloadedLauncher([sys.executable, "-c", code], dict(os.environ))


def test_a_server_that_never_gets_ready_is_killed_and_raises() -> None:
    """A hung server cannot hang the worker: past the reply timeout it is killed."""
    with pytest.raises(SegmentServerLost, match=r"no answer in 0\.2 s"):
        PreloadedLauncher([sys.executable, "-c", SLEEP], dict(os.environ), 0.2)


def test_a_server_that_stays_after_the_hang_up_is_killed() -> None:
    """close() kills a server that is still there a few seconds after its pipe closed."""
    code = f"import os, sys; os.write(int(sys.argv[2]), b'1\\n'); {SLEEP}"
    launcher = PreloadedLauncher([sys.executable, "-c", code], dict(os.environ))
    launcher.close()


def test_the_fork_loop_refuses_to_fork_with_a_second_thread() -> None:
    """A thread in the server would be copied into every child half-dead; the loop raises."""
    requests_r, requests_w = os.pipe()
    responses_r, responses_w = os.pipe()
    request = StartSegmentRequest(argv=["x"], traceparent=None).model_dump_json()
    os.write(requests_w, request.encode() + b"\n")
    os.close(requests_w)
    stop = threading.Event()
    thread = threading.Thread(target=stop.wait)
    thread.start()
    try:
        with pytest.raises(ForkUnsafe):
            serve_forks(requests_r, responses_w)
    finally:
        stop.set()
        thread.join()
        os.close(responses_r)
