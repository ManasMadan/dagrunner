"""A stand-in for the segment process: starts a grandchild in its own group, then waits.

Usage: `python -m modules.workers.tests.group_child PID_FILE MODE [segment arguments...]`. The
grandchild writes its PID to PID_FILE once it is ready, and sleeps. With MODE `ignore_term` the
grandchild ignores SIGTERM, so only SIGKILL ends it; with `plain` it takes the default action.
"""

import subprocess
import sys
import time

GRANDCHILD = """
import signal, sys, time
from pathlib import Path
if sys.argv[2] == "ignore_term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path(sys.argv[1]).write_text(str(__import__("os").getpid()))
time.sleep(600)
"""

subprocess.Popen([sys.executable, "-c", GRANDCHILD, sys.argv[1], sys.argv[2]])
time.sleep(600)
