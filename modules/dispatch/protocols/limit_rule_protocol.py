"""The protocol every concurrency limit implements."""

from typing import Protocol

from modules.dispatch.dto.limit_demand_dto import LimitDemand
from modules.runs import Run
from modules.workflows import WorkflowSnapshot


class LimitRule(Protocol):
    """One kind of concurrency limit (spec section 13)."""

    def demand(self, run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None:
        """Return the limit this rule puts on `run`, read from its pinned `snapshot`, or None."""
        ...
