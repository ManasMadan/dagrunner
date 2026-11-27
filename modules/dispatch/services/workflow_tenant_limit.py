"""The workflow limit per tenant: one tenant's runs in progress."""

from modules.dispatch.dto.limit_demand_dto import LimitDemand
from modules.runs import Run
from modules.workflows import WorkflowSnapshot


class WorkflowTenantLimit:
    """Limits one tenant's runs in progress (`concurrency.per_tenant`).

    The tenant's override wins when there is one, else the default; a tenant with neither is
    not limited by this rule.
    """

    def demand(self, run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None:
        """Return the run's tenant's limit, or None when that tenant has none."""
        concurrency = snapshot.concurrency
        if concurrency is None:
            return None
        tenant = run.tenant_id
        limit = concurrency.per_tenant_overrides.get(tenant, concurrency.per_tenant_max_runs)
        if limit is None:
            return None
        name = run.workflow_name
        return LimitDemand(f"wf:{name}:tenant:{tenant}", limit, name, None, tenant)
