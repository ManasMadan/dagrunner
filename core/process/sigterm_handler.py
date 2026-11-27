"""Turn SIGTERM into a shutdown request instead of an abrupt exit."""

import signal
from types import FrameType

from core.process.shutdown_flag import ShutdownFlag


def install_sigterm_handler(flag: ShutdownFlag) -> None:
    """Set `flag` on SIGTERM, so the process's loop can finish what it holds and stop.

    Docker sends SIGTERM on `docker compose stop` and on a deploy; a worker hands its run back
    rather than dying mid-segment (spec section 6, point 14).
    """

    def handle(_signum: int, _frame: FrameType | None) -> None:
        """Record the request; the loop acts on it."""
        flag.set()

    signal.signal(signal.SIGTERM, handle)
