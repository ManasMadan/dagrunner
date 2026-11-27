"""Checks a run against a set of limit rules inside the caller's transaction."""

from collections.abc import Sequence

from modules.dispatch.dto.limit_demand_dto import LimitDemand
from modules.dispatch.protocols.dispatch_unit_of_work_protocol import DispatchUnitOfWork
from modules.dispatch.protocols.limit_rule_protocol import LimitRule
from modules.runs import Run
from modules.workflows import WorkflowSnapshot


class LimitGate:
    """Says whether a run fits under its limits (spec section 13).

    It takes the advisory lock of every limit that applies before it counts, so two writers
    checking the same limit take turns and neither counts a slot the other is about to fill.
    The locks last until the caller's transaction ends, which is after the caller has fired its
    event, so the next writer's count includes this run. The caller checks one run per
    transaction, so a transaction only ever holds one run's keys, taken in sorted order, and two
    writers cannot deadlock on them.
    """

    def __init__(self, rules: Sequence[LimitRule]) -> None:
        """Check `rules`, in this order."""
        self._rules = tuple(rules)

    def blocked_by(
        self, uow: DispatchUnitOfWork, run: Run, snapshot: WorkflowSnapshot
    ) -> LimitDemand | None:
        """Return the first limit `run` has no room under, or None when it fits them all."""
        demands = self.demands(run, snapshot)
        uow.locks.acquire([demand.key for demand in demands])
        for demand in demands:
            if _count(uow, demand) >= demand.limit:
                return demand
        return None

    def demands(self, run: Run, snapshot: WorkflowSnapshot) -> list[LimitDemand]:
        """Return the limits that apply to `run`, in rule order, without touching the database."""
        return [
            demand for rule in self._rules if (demand := rule.demand(run, snapshot)) is not None
        ]


def _count(uow: DispatchUnitOfWork, demand: LimitDemand) -> int:
    """Count the runs holding a slot of `demand`'s limit."""
    if demand.node is None:
        return uow.runs.count_in_progress(demand.workflow_name, demand.tenant_id)
    return uow.runs.count_holding_node(demand.workflow_name, demand.node, demand.tenant_id)
