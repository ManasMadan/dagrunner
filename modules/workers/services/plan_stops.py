"""Work out where a segment must stop (spec section 6, points 1 to 3)."""

from collections.abc import Sequence

from modules.workers.dto.stops_dto import Stops
from modules.workflows import WorkflowSnapshot


def plan_stops(snapshot: WorkflowSnapshot, pool: str, segment_nodes: Sequence[str]) -> Stops:
    """Stop before every node of another pool or with a limit, and after every limited node.

    The nodes the segment starts at are left out of `before`, or it would stop before running
    anything.
    """
    limited = sorted(name for name, node in snapshot.nodes.items() if node.concurrency is not None)
    before = sorted(
        name
        for name, node in snapshot.nodes.items()
        if (node.runs_on != pool or node.concurrency is not None) and name not in segment_nodes
    )
    return Stops(before=tuple(before), after=tuple(limited))
