"""Where a node's progress reports go."""

from typing import Protocol

from modules.runs import Progress


class ProgressSink(Protocol):
    """Records the latest progress a node reported; the segment runner writes it to the run."""

    def record(self, progress: Progress) -> None:
        """Record one progress report."""
        ...
