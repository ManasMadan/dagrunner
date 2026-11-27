"""What the worker needs from the complete operation in `modules/runs`."""

from typing import Protocol

from core.types import RunId
from modules.runs import Run, SegmentOutcome


class CompleteOperation(Protocol):
    """Records how a segment ended (`CompleteSegment`)."""

    def execute(self, run_id: RunId, segment: int, outcome: SegmentOutcome) -> Run | None:
        """Record `outcome`; None when the segment is stale."""
        ...
