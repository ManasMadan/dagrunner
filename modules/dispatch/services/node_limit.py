"""The node limit: runs holding one node's slot, across every tenant."""

from modules.dispatch.dto.limit_demand_dto import LimitDemand
from modules.dispatch.services.segment_node_limits import segment_node_limits
from modules.runs import Run
from modules.workflows import WorkflowSnapshot


class NodeLimit:
    """Limits the runs holding a node's slot, all tenants together (`concurrency.max`)."""

    def demand(self, run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None:
        """Return the limit of the node the segment starts at, or None when it has none."""
        limits = segment_node_limits(run, snapshot)
        if limits is None:
            return None
        node, concurrency = limits
        if concurrency.max is None:
            return None
        name = run.workflow_name
        return LimitDemand(f"node:{name}:{node}", concurrency.max, name, node, None)
