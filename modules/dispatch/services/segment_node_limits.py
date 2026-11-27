"""The node limits a segment is subject to, if any."""

from modules.runs import Run
from modules.workflows import NodeConcurrency, WorkflowSnapshot


def segment_node_limits(run: Run, snapshot: WorkflowSnapshot) -> tuple[str, NodeConcurrency] | None:
    """Return the node a segment starts at and its limits, when a node limit can apply.

    A limited node always runs as a segment of its own (spec section 6, point 3), so a node
    limit applies only when the segment is exactly one node and that node has limits.
    """
    if len(run.segment_nodes) != 1:
        return None
    (node,) = run.segment_nodes
    concurrency = snapshot.nodes[node].concurrency
    if concurrency is None:
        return None
    return node, concurrency
