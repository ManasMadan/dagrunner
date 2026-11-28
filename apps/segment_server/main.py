"""The segment server a worker starts once (spec section 12): `python -m apps.segment_server.main
REQUESTS_FD RESPONSES_FD`.

Importing `apps.segment.main` loads LangGraph, LangChain and the platform, the 3 s every fresh
segment process used to pay. This process pays it once and then forks each segment from the
loaded state. It imports only: it reads no settings, opens no connection and starts no thread,
so a child inherits nothing it should not share; each child sets up logging, telemetry, the
database and the checkpointer itself, as the segment process always has, and imports the
managers there. The worker's request pipe closing ends the server.
"""

import argparse
import sys
from collections.abc import Sequence

from pydantic import BaseModel

from apps.segment.main import main as run_segment
from modules.workers.services.fork_server import serve_forks


class _Args(BaseModel):
    """The command line, parsed: the server's ends of the two pipes."""

    requests_fd: int
    responses_fd: int


def main(argv: Sequence[str] | None = None) -> int:
    """Serve forks until the worker hangs up; in a forked child, run the segment and return."""
    parser = argparse.ArgumentParser(description="Fork segments for a worker.")
    parser.add_argument("requests_fd")
    parser.add_argument("responses_fd")
    args = _Args.model_validate(vars(parser.parse_args(argv)))
    segment_argv = serve_forks(args.requests_fd, args.responses_fd)
    return 0 if segment_argv is None else run_segment(segment_argv)


if __name__ == "__main__":
    sys.exit(main())
