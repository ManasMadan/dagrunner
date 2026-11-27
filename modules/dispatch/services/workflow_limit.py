"""The workflow limit: runs in progress across every tenant."""

from modules.dispatch.dto.limit_demand_dto import LimitDemand
from modules.runs import Run
from modules.workflows import WorkflowSnapshot


class WorkflowLimit:
    """Limits a workflow's runs in progress, all tenants together (`concurrency.max_runs`)."""

    def demand(self, run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None:
        """Return the workflow's run limit, or None when it has none."""
        concurrency = snapshot.concurrency
        if concurrency is None or concurrency.max_runs is None:
            return None
        name = run.workflow_name
        return LimitDemand(f"wf:{name}", concurrency.max_runs, name, None, None)
