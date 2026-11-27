"""The step rule of spec section 6, point 4: which pool runs the nodes of one step."""

from collections.abc import Sequence

from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot
from modules.workflows.errors import EmptyStep, StepRuleViolation


def pool_for_step(snapshot: WorkflowSnapshot, nodes: Sequence[str]) -> str:
    """Return the one pool that runs `nodes` together.

    LangGraph runs a step in one process, so the nodes must share a pool, and a node with a
    concurrency limit must be alone, so its slot is held for exactly that node. A step always
    has at least one node, so an empty list is a caller's bug and raises the permanent
    `EmptyStep`.
    """
    if not nodes:
        raise EmptyStep
    settings = [snapshot.nodes[node] for node in nodes]
    pools = {node.runs_on for node in settings}
    if len(pools) > 1:
        spread = ", ".join(f"{node.name} on {node.runs_on}" for node in settings)
        raise StepRuleViolation("step_spans_pools", f"one step runs on several pools: {spread}")
    limited = [node.name for node in settings if node.concurrency is not None]
    if limited and len(settings) > 1:
        verb = "has a limit and must" if len(limited) == 1 else "each have a limit and must each"
        message = f"{', '.join(limited)} {verb} run alone, not in one step with {list(nodes)}"
        raise StepRuleViolation("limited_node_not_alone", message)
    (pool,) = pools
    return pool
