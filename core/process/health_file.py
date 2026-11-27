"""A file a process touches while it is healthy, for a container health check to read."""

import time
from pathlib import Path


class HealthFile:
    """A file whose modification time says when the process last showed it was alive.

    A process with no HTTP port (the scheduler, a worker) touches it from its loop, and
    `python -m apps.health.main` checks how old it is.
    """

    def __init__(self, path: Path) -> None:
        """Use the file at `path`."""
        self._path = path

    def touch(self) -> None:
        """Mark the process alive now."""
        self._path.touch()

    def is_fresh(self, max_age_s: float) -> bool:
        """Say whether the file was touched within the last `max_age_s` seconds; no file is not."""
        try:
            touched_at = self._path.stat().st_mtime
        except FileNotFoundError:
            return False
        return time.time() - touched_at <= max_age_s
