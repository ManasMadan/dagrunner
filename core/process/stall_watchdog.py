"""Ends a process whose loop has stopped touching its health file, so Compose restarts it."""

import threading
import time
from collections.abc import Callable

from core.logging import setup_logger
from core.process.health_file import HealthFile
from core.process.shutdown_flag import ShutdownFlag

STALL_EXIT_CODE = 1

logger = setup_logger(__name__)


class StallWatchdog:
    """Watches the health file from a daemon thread and exits the process once it goes stale.

    Compose restarts a container when its process exits, not when its health check fails, so a
    scheduler or worker stuck inside one call would sit unhealthy for good. The stuck loop
    cannot notice for itself, which is why a second thread does. That thread is not the main
    one, so `exit` must end the whole process (`os._exit`). Once a shutdown is asked for, the
    watchdog stands down: SIGTERM still ends the process with 0, and Compose kills one that
    takes too long. A process frozen as a whole (SIGSTOP, `docker pause`) freezes this thread
    too, and is left to the health check.
    """

    def __init__(
        self,
        health: HealthFile,
        stall_timeout_s: float,
        shutdown: ShutdownFlag,
        exit: Callable[[int], object],
        check_interval_s: float = 1.0,
    ) -> None:
        """Keep the health file, the limit, the shutdown flag and the way to end the process."""
        self._health = health
        self._stall_timeout_s = stall_timeout_s
        self._shutdown = shutdown
        self._exit = exit
        self._check_interval_s = check_interval_s

    def start(self) -> None:
        """Touch the file, so a loop that has not run yet is not taken as stuck, then watch."""
        self._health.touch()
        threading.Thread(target=self._watch, name="stall-watchdog", daemon=True).start()

    def _watch(self) -> None:
        """Check every `check_interval_s` until the process is stalled or shutting down."""
        while not self._shutdown.is_set():
            if not self._health.is_fresh(self._stall_timeout_s):
                logger.error("loop_stalled", stall_timeout_s=self._stall_timeout_s)
                self._exit(STALL_EXIT_CODE)
                return
            time.sleep(self._check_interval_s)
