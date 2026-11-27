"""Holding two threads at one point, so a test can make a race happen every time."""

import threading

MEET_TIMEOUT_S = 10.0


class Meeting:
    """Holds the first two callers of `wait` until both have arrived; later ones pass through."""

    def __init__(self) -> None:
        """Let two callers meet."""
        self._barrier = threading.Barrier(2)
        self._lock = threading.Lock()
        self._calls = 0

    def wait(self) -> None:
        """Wait for the other thread, on the first two calls only."""
        with self._lock:
            self._calls += 1
            held = self._calls <= 2
        if held:
            self._barrier.wait(timeout=MEET_TIMEOUT_S)
