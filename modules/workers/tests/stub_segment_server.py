"""A segment server whose children run a test script instead of a segment.

Usage: `python -m modules.workers.tests.stub_segment_server SCRIPT REQUESTS_FD RESPONSES_FD`.
It runs the real fork loop; each forked child runs SCRIPT as `__main__`, with the segment's
arguments in `sys.argv[1:]`, as `python SCRIPT ARGS...` would.
"""

import runpy
import sys

from modules.workers.services.fork_server import serve_forks

segment_argv = serve_forks(int(sys.argv[2]), int(sys.argv[3]))
if segment_argv is not None:
    sys.argv = [sys.argv[1], *segment_argv]
    runpy.run_path(sys.argv[0], run_name="__main__")
