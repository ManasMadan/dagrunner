"""How the worker starts a segment's child process."""

from pathlib import Path
from typing import Protocol

from core.types import RunId
from modules.workers.protocols.child_process_protocol import ChildProcess


class ChildLauncher(Protocol):
    """Starts the process that runs one segment of a run."""

    def start(
        self, run_id: RunId, segment: int, pool: str, report_file: Path, traceparent: str | None
    ) -> ChildProcess:
        """Start the segment; the child leaves its report at `report_file`."""
        ...
