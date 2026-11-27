"""The health file, the shutdown flag and the SIGTERM handler."""

import os
import signal
import time
from pathlib import Path

from core.process import HealthFile, ShutdownFlag, install_sigterm_handler


def test_health_file_fresh_stale_and_missing(tmp_path: Path) -> None:
    """A file touched just now is fresh; one older than the limit, or none at all, is not."""
    health = HealthFile(tmp_path / "health")
    assert not health.is_fresh(10.0)
    health.touch()
    assert health.is_fresh(10.0)
    old = time.time() - 60
    os.utime(tmp_path / "health", (old, old))
    assert not health.is_fresh(10.0)
    health.touch()
    assert health.is_fresh(10.0)


def test_the_shutdown_flag_starts_clear_and_stays_set() -> None:
    """Setting the flag is for good: a process shuts down once."""
    flag = ShutdownFlag()
    assert not flag.is_set()
    flag.set()
    assert flag.is_set()


def test_sigterm_sets_the_flag() -> None:
    """Once the handler is in, SIGTERM to this process sets the flag instead of ending it."""
    previous = signal.getsignal(signal.SIGTERM)
    flag = ShutdownFlag()
    try:
        install_sigterm_handler(flag)
        os.kill(os.getpid(), signal.SIGTERM)
        assert flag.is_set()
    finally:
        signal.signal(signal.SIGTERM, previous)
