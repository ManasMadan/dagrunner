"""The node limit per tenant: one tenant's runs holding one node's slot."""

from modules.dispatch.dto.limit_demand_dto import LimitDemand
from modules.dispatch.services.segment_node_limits import segment_node_limits
from modules.runs import Run
from modules.workflows import WorkflowSnapshot


class NodeTenantLimit:
    """Limits one tenant's runs holding a node's slot (`concurrency.per_tenant`).

    The tenant's override wins when there is one, else the default.
    """

    def demand(self, run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None:
        """Return the run's tenant's limit on the node the segment starts at, or None."""
        limits = segment_node_limits(run, snapshot)
        if limits is None:
            return None
        node, concurrency = limits
        tenant = run.tenant_id
        limit = concurrency.per_tenant_overrides.get(tenant, concurrency.per_tenant_max)
        if limit is None:
            return None
        name = run.workflow_name
        return LimitDemand(f"node:{name}:{node}:tenant:{tenant}", limit, name, node, tenant)
