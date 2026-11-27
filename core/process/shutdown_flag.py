"""The request to shut down, set by a signal handler and read by a process's loop."""

import threading


class ShutdownFlag:
    """Says whether the process was asked to shut down. Once set it stays set.

    It is an `Event` underneath, so a signal handler can set it while the loop reads it.
    """

    def __init__(self) -> None:
        """Start clear."""
        self._event = threading.Event()

    def set(self) -> None:
        """Ask the process to shut down."""
        self._event.set()

    def is_set(self) -> bool:
        """Say whether a shutdown was asked for."""
        return self._event.is_set()
