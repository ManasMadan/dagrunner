"""End a child process whose worker is gone, so no graph runs on with nobody to record it."""

import os
import threading
import time
from collections.abc import Callable
from typing import NoReturn

from core.logging import setup_logger

# The exit code of a child that ended because its parent died. It is a fixed fact of the code,
# like the fault exit code, so the two can be told apart from any other exit.
ORPHAN_EXIT_CODE = 71

logger = setup_logger(__name__)


def watch_parent(parent_pid: int, exit: Callable[[int], NoReturn], interval_s: float = 1.0) -> None:
    """Call `exit(ORPHAN_EXIT_CODE)` once `parent_pid` is gone: now, or from a daemon thread.

    The worker passes its own PID on the command line. A child cannot learn it reliably for
    itself: if the worker dies before the child reads `os.getppid()`, the child is already
    someone else's and would wait on its new parent forever. A dead parent's children are
    handed to another process, so the parent ID differs from `parent_pid` from then on. The
    thread is not the main one, so `exit` must end the whole process (`os._exit`).
    """

    # The first check runs here, on the calling thread, so a parent that is gone already
    # stops the process before it does anything else.
    _exit_if_orphaned(parent_pid, exit)

    def watch() -> None:
        """Check on the parent every `interval_s` seconds."""
        while True:
            time.sleep(interval_s)
            _exit_if_orphaned(parent_pid, exit)

    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def _exit_if_orphaned(parent_pid: int, exit: Callable[[int], NoReturn]) -> None:
    """Call `exit(ORPHAN_EXIT_CODE)` if this process's parent is not `parent_pid` any more."""
    if os.getppid() != parent_pid:
        logger.warning("parent_gone", parent_pid=parent_pid)
        exit(ORPHAN_EXIT_CODE)
