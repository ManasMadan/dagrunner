"""Record how far a long node has got."""

from modules.graph.errors import InvalidProgress
from modules.graph.services.run_context import run_context
from modules.graph.services.segment_bound import current_binding
from modules.runs import Progress


def report_progress(done: int, total: int, note: str | None = None) -> None:
    """Record that the running node has done `done` of `total`, with an optional note.

    Raises `InvalidProgress` unless `total` is at least 1 and `done` lies between 0 and it,
    and `NotInSegment` outside a node of a segment.
    """
    binding = current_binding()
    if total < 1 or not 0 <= done <= total:
        raise InvalidProgress(done, total)
    node = run_context().node
    binding.progress.record(Progress(node, done, total, note, at=binding.clock.now()))
