"""Starts a segment's child process in its own process group."""

import os
import signal
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from core.types import RunId
from modules.workers.protocols.child_process_protocol import ChildProcess


class SubprocessLauncher:
    """Runs `command` plus the segment's arguments as a new session, so it leads its own group.

    Stopping the child then signals the whole group: whatever the child started (a tool, a
    shell) goes with it, and nothing of a killed segment keeps running.
    """

    def __init__(self, command: Sequence[str], env: Mapping[str, str]) -> None:
        """Keep the command (`python -m apps.segment.main` in a worker) and the child's env."""
        self._command = tuple(command)
        self._env = dict(env)

    def start(
        self, run_id: RunId, segment: int, pool: str, report_file: Path, traceparent: str | None
    ) -> ChildProcess:
        """Start the segment. The child gets this process's PID, so it can tell when we die.

        The trace context travels as the `TRACEPARENT` variable, the usual environment
        carrier, because the child's command line takes no trace argument.
        """
        args = [
            *self._command,
            "--run-id",
            str(run_id),
            "--segment",
            str(segment),
            "--pool",
            pool,
            "--report-file",
            str(report_file),
            "--parent-pid",
            str(os.getpid()),
        ]
        env = self._env if traceparent is None else self._env | {"TRACEPARENT": traceparent}
        return _GroupProcess(subprocess.Popen(args, env=env, start_new_session=True))


class _GroupProcess:
    """A child that leads its own process group; stopping it signals the group."""

    def __init__(self, popen: subprocess.Popen[bytes]) -> None:
        """Wrap the started process."""
        self._popen = popen

    def poll(self) -> int | None:
        """Return the exit code once the child has ended (negative for a signal), else None."""
        return self._popen.poll()

    def terminate(self) -> None:
        """Send SIGTERM to the group."""
        self._signal(signal.SIGTERM)

    def kill(self) -> None:
        """Send SIGKILL to the group."""
        self._signal(signal.SIGKILL)

    def _signal(self, signum: signal.Signals) -> None:
        """Signal the whole group, even once the child itself has exited and been reaped.

        A process the child started (one that ignores SIGTERM, say) stays in the group after
        the child is gone, and it must be stopped too. The group's ID is the child's PID, and
        the kernel does not give that number to a new process while any process of the group
        is left, so the signal cannot land on someone else's processes. A group with nothing
        left in it raises `ProcessLookupError`: there is nothing to stop.
        """
        try:
            os.killpg(self._popen.pid, signum)
        except ProcessLookupError:
            return
