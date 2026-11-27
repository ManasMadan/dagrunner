"""The protocol that names the queue a run is published to."""

from typing import Protocol


class Router(Protocol):
    """Maps a pool to the queue its workers consume."""

    def queue_for(self, pool: str) -> str:
        """Return the queue for `pool`."""
        ...
