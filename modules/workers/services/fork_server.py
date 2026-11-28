"""The loop of the segment server: fork a ready-imported child for each segment a worker asks for.

Starting Python and importing LangGraph, LangChain and the platform takes about 3 seconds, and
a fresh child process per segment paid that every time. The segment server pays it once: its
app imports the segment entry point and then calls `serve_forks`, which forks one child per
request. A forked child starts with those modules already loaded.

The protocol is one JSON line per request on `requests_fd` and one JSON line per answer on
`responses_fd`, strictly in turn, after a first line with the server's PID that says it is
ready, so the server never needs a second thread or a signal handler. A start request is
answered with the child's PID once the child leads its own session; a poll request reaps the
child if it has ended and answers with its exit code (negative for a signal, as `subprocess`
gives it), or null. End of file on `requests_fd` means the worker is gone, and the server
returns at once: its children then see their parent gone and end with the orphan exit code, as
a child of a dead worker always has.
"""

import gc
import os
import sys
import threading
from typing import Annotated

from pydantic import Field, TypeAdapter

from modules.workers.errors.fork_unsafe_error import ForkUnsafe
from modules.workers.schemas.poll_segment_request import PollSegmentRequest
from modules.workers.schemas.start_segment_request import StartSegmentRequest

_REQUEST = TypeAdapter[StartSegmentRequest | PollSegmentRequest](
    Annotated[StartSegmentRequest | PollSegmentRequest, Field(discriminator="kind")]
)
_REPLY = TypeAdapter(int | None)


def serve_forks(requests_fd: int, responses_fd: int) -> list[str] | None:
    """Answer requests until the worker hangs up (None), or return a forked child's command line.

    The call returns twice over: in the server, with None once the worker has gone; in each
    child, with the segment's arguments, after the child has dropped the server's pipes. The
    caller runs the segment with them and exits the usual way, so the child's exit handlers
    (the telemetry flush among them) run as they would in a fresh process.
    """
    server_pid = os.getpid()
    with os.fdopen(requests_fd, "rb") as requests, os.fdopen(responses_fd, "wb", 0) as responses:
        # The first line says the server is ready: its imports are done.
        responses.write(_REPLY.dump_json(server_pid) + b"\n")
        for line in requests:
            request = _REQUEST.validate_json(line)
            if isinstance(request, PollSegmentRequest):
                responses.write(_REPLY.dump_json(_reap(request.pid)) + b"\n")
                continue
            pid = _fork()
            if pid == 0:
                requests.close()
                responses.close()
                _set_traceparent(request.traceparent)
                return [*request.argv, "--parent-pid", str(server_pid)]
            responses.write(_REPLY.dump_json(pid) + b"\n")
    return None


def _fork() -> int:
    """Fork; the child leads a new session before the parent learns its PID.

    The worker stops a segment by signalling its process group, so the group must exist by the
    time the worker holds the PID: a signal sent earlier would find no group and be lost. The
    child closes its end of a pipe once it has called `setsid`, and the parent waits for that.
    Output buffered here is flushed first, or both processes would write it.

    `gc.freeze` moves everything the server has loaded out of the collector's sight, so the
    child's collections, and above all the full one as it exits, skip the imported modules: it
    takes a warm child's exit from about half a second to a tenth, and the pages stay shared.
    """
    threads = threading.active_count()
    if threads != 1:
        raise ForkUnsafe(threads)
    sys.stdout.flush()
    sys.stderr.flush()
    gc.freeze()
    ready_r, ready_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.setsid()
        os.close(ready_r)
        os.close(ready_w)
        return 0
    os.close(ready_w)
    os.read(ready_r, 1)
    os.close(ready_r)
    return pid


def _reap(pid: int) -> int | None:
    """Return child `pid`'s exit code if it has ended, reaping it; None while it runs."""
    reaped, status = os.waitpid(pid, os.WNOHANG)
    return None if reaped == 0 else os.waitstatus_to_exitcode(status)


def _set_traceparent(traceparent: str | None) -> None:
    """Give the child its segment's trace context, the variable a fresh child would get."""
    if traceparent is None:
        os.environ.pop("TRACEPARENT", None)
    else:
        os.environ["TRACEPARENT"] = traceparent
