"""Starts each segment as a fork of a segment server that has the heavy modules imported."""

import os
import select
import signal
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import TypeAdapter

from core.logging import setup_logger
from core.types import RunId
from modules.workers.errors.segment_server_lost_error import SegmentServerLost
from modules.workers.protocols.child_process_protocol import ChildProcess
from modules.workers.schemas.poll_segment_request import PollSegmentRequest
from modules.workers.schemas.start_segment_request import StartSegmentRequest

# How long the server may take to answer. The first answer waits for its imports, which take
# about 3 s warm and far longer on a cold disk; a server silent for this long is taken as hung.
REPLY_TIMEOUT_S = 120.0
# How long `close` waits for the server to leave once it has hung up on it.
CLOSE_WAIT_S = 5.0

_PID = TypeAdapter(int)
_RETURNCODE = TypeAdapter(int | None)

logger = setup_logger(__name__)


class PreloadedLauncher:
    """Asks a long-lived segment server (`apps.segment_server.main`) to fork each segment.

    The child's contract is the one `SubprocessLauncher` gives: the same arguments, its own
    session, so stopping it signals the whole group, the report file, the exit codes, the
    environment, and logging, telemetry and the database opened in the child itself. Only
    two things differ: the child's parent is the server, so `--parent-pid` names the server,
    which leaves as soon as this process is gone; and the server reaps the child, so polling
    asks the server. A server that has died is started again for the next segment.
    """

    def __init__(
        self,
        command: Sequence[str],
        env: Mapping[str, str],
        reply_timeout_s: float = REPLY_TIMEOUT_S,
    ) -> None:
        """Start the server and wait until it is ready, so the first segment starts at once.

        The wait (the server's imports) happens here, before the worker takes any run: a
        start that blocked for the imports while holding a claimed run would miss heartbeats.
        """
        self._command = tuple(command)
        self._env = dict(env)
        self._reply_timeout_s = reply_timeout_s
        self._server = self._spawn()

    def start(
        self, run_id: RunId, segment: int, pool: str, report_file: Path, traceparent: str | None
    ) -> ChildProcess:
        """Fork the segment from the server, first starting a new server if the last one died.

        Starting a new server here waits for its imports while the run is held; that is a few
        seconds against a heartbeat timeout of 30, and only after a server has died. A server
        that dies during this call raises `SegmentServerLost`; the next call starts a new one.
        """
        returncode = self._server.returncode()
        if returncode is not None:
            logger.warning("segment_server_restarted", returncode=returncode)
            # The dead one is closed only once a new one is up: if starting it raises, the
            # next call finds the dead one still here and closes it then, once.
            dead = self._server
            self._server = self._spawn()
            dead.close()
        argv = [
            "--run-id",
            str(run_id),
            "--segment",
            str(segment),
            "--pool",
            pool,
            "--report-file",
            str(report_file),
        ]
        request = StartSegmentRequest(argv=argv, traceparent=traceparent)
        pid = _PID.validate_json(self._server.ask(request.model_dump_json()))
        return _ForkedChild(self._server, pid)

    def close(self) -> None:
        """Hang up on the server and wait for it to leave."""
        self._server.close()

    def _spawn(self) -> _Server:
        """Start a server in its own session, so a terminal's Ctrl-C does not reach it.

        On macOS the Objective-C runtime kills a forked child that initialises a class, in case
        another thread of the parent was halfway through initialising it; the proxy lookup of
        the telemetry exporter does that. The server has one thread when it forks (the fork
        loop refuses otherwise), so nothing can be halfway, and I turn the check off. Other
        platforms ignore the variable.
        """
        env = self._env | {"OBJC_DISABLE_INITIALIZE_FORK_SAFETY": "YES"}
        return _Server(self._command, env, self._reply_timeout_s)


class _Server:
    """One segment server process and the two pipes to it."""

    def __init__(
        self, command: tuple[str, ...], env: dict[str, str], reply_timeout_s: float
    ) -> None:
        """Start the server and wait for its first line, which says it is ready to fork.

        It gets its ends of the pipes as its last two arguments.
        """
        requests_r, self._requests = os.pipe()
        self._responses, responses_w = os.pipe()
        self._popen = subprocess.Popen(
            [*command, str(requests_r), str(responses_w)],
            env=env,
            pass_fds=(requests_r, responses_w),
            start_new_session=True,
        )
        os.close(requests_r)
        os.close(responses_w)
        self._reply_timeout_s = reply_timeout_s
        self._buffer = b""
        try:
            self._read_line()
        except SegmentServerLost:
            os.close(self._requests)
            os.close(self._responses)
            self._popen.wait()
            raise

    def returncode(self) -> int | None:
        """The server's exit code once it has ended; None while it runs."""
        return self._popen.poll()

    def ask(self, request: str) -> bytes:
        """Send one request line and return the answer line.

        A server that has gone raises `SegmentServerLost`.
        """
        try:
            os.write(self._requests, request.encode() + b"\n")
        except BrokenPipeError as exc:
            raise SegmentServerLost("it no longer reads its pipe") from exc
        return self._read_line()

    def _read_line(self) -> bytes:
        """Return the server's next line.

        A server that closed its end, or stays silent past the reply timeout, is killed and
        raises `SegmentServerLost`, so a hung server cannot hang the worker.
        """
        while b"\n" not in self._buffer:
            readable, _, _ = select.select([self._responses], [], [], self._reply_timeout_s)
            if not readable:
                self._popen.kill()
                raise SegmentServerLost(f"no answer in {self._reply_timeout_s:g} s")
            chunk = os.read(self._responses, 4096)
            if not chunk:
                self._popen.kill()
                raise SegmentServerLost("it closed its pipe")
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line

    def close(self) -> None:
        """Close our ends of the pipes, which tells the server to leave, and reap it.

        A server still there after `CLOSE_WAIT_S` is not reading its pipe, so it is killed.
        """
        os.close(self._requests)
        os.close(self._responses)
        try:
            self._popen.wait(CLOSE_WAIT_S)
        except subprocess.TimeoutExpired:
            self._popen.kill()
            self._popen.wait()


class _ForkedChild:
    """A segment forked by the server; it leads its own process group."""

    def __init__(self, server: _Server, pid: int) -> None:
        """Keep the server that forked it, which is the one that can reap it."""
        self._server = server
        self._pid = pid
        self._returncode: int | None = None

    def poll(self) -> int | None:
        """Return the exit code once the child has ended (negative for a signal), else None.

        If its server is gone, nobody here can learn how the child ended, and the child is
        ending itself as an orphan anyway: its group is killed, so nothing of it runs on, and
        it counts as killed. A report it already wrote still decides the outcome.
        """
        if self._returncode is not None:
            return self._returncode
        request = PollSegmentRequest(pid=self._pid).model_dump_json()
        try:
            self._returncode = _RETURNCODE.validate_json(self._server.ask(request))
        except SegmentServerLost:
            logger.warning("segment_server_lost", pid=self._pid)
            self.kill()
            self._returncode = -signal.SIGKILL
        return self._returncode

    def terminate(self) -> None:
        """Send SIGTERM to the group."""
        self._signal(signal.SIGTERM)

    def kill(self) -> None:
        """Send SIGKILL to the group."""
        self._signal(signal.SIGKILL)

    def _signal(self, signum: signal.Signals) -> None:
        """Signal the whole group, even after the child itself has been reaped.

        As with `SubprocessLauncher`: the group's ID is the child's PID, which the kernel does
        not reuse while any process of the group is left, and an empty group raises
        `ProcessLookupError`, meaning there is nothing to stop.
        """
        try:
            os.killpg(self._pid, signum)
        except ProcessLookupError:
            return
