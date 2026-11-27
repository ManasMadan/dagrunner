"""Builds the dispatch module's objects.

The limit rules come in two lists: the workflow-level ones checked when a run is admitted, and
the node-level ones checked when it is dispatched. A new kind of limit is a new `LimitRule` and
one entry in a list. The workflow limit comes before the tenant one, so a run blocked by both
is reported as blocked for everyone and ends the admit pass. `PoolRouter` takes nothing, so the
apps build it where they use it.
`RepublishDispatched` and the two scheduler jobs take only what the platform and the
scheduler app hold, so those build them from their constructors.
"""

from collections.abc import Callable

from core.broker import Producer
from core.clock import Clock
from modules.dispatch.protocols.dispatch_unit_of_work_protocol import DispatchUnitOfWorkFactory
from modules.dispatch.protocols.limit_rule_protocol import LimitRule
from modules.dispatch.protocols.router_protocol import Router
from modules.dispatch.services.admit_runs_service import AdmitRuns
from modules.dispatch.services.dispatch_runs_service import DispatchRuns
from modules.dispatch.services.limit_gate import LimitGate
from modules.dispatch.services.node_limit import NodeLimit
from modules.dispatch.services.node_tenant_limit import NodeTenantLimit
from modules.dispatch.services.workflow_limit import WorkflowLimit
from modules.dispatch.services.workflow_tenant_limit import WorkflowTenantLimit
from modules.runs import Transitioner

ADMIT_RULES: tuple[LimitRule, ...] = (WorkflowLimit(), WorkflowTenantLimit())
DISPATCH_RULES: tuple[LimitRule, ...] = (NodeLimit(), NodeTenantLimit())


def build_admit_runs(
    uow_factory: DispatchUnitOfWorkFactory,
    transitioner: Transitioner,
    dispatch: Callable[..., object],
    batch: int = 100,
) -> AdmitRuns:
    """Build `AdmitRuns` behind a gate of the workflow-level limits."""
    return AdmitRuns(uow_factory, transitioner, LimitGate(ADMIT_RULES), dispatch, batch)


def build_dispatch_runs(
    uow_factory: DispatchUnitOfWorkFactory,
    transitioner: Transitioner,
    producer: Producer,
    router: Router,
    clock: Clock,
    batch: int = 100,
) -> DispatchRuns:
    """Build `DispatchRuns` behind a gate of the node-level limits."""
    return DispatchRuns(
        uow_factory, transitioner, LimitGate(DISPATCH_RULES), producer, router, clock, batch
    )
