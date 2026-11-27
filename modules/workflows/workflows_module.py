"""Builds the workflows module's objects.

The values, the loaders and the module-level registry need no building. Registration is built
here on that registry; `shape_of` comes in from the caller, because it lives in
`modules/graph`, above this module.
"""

from collections.abc import Callable, Mapping

from core.clock import Clock
from modules.workflows.dto.graph_shape_dto import GraphShape
from modules.workflows.dto.node_defaults_dto import NodeDefaults
from modules.workflows.dto.pool_dto import Pool
from modules.workflows.protocols.workflows_unit_of_work_protocol import WorkflowsUnitOfWorkFactory
from modules.workflows.services.register_workflows_service import RegisterWorkflows
from modules.workflows.services.workflow_registry import get_builder


def build_register_workflows(
    uow_factory: WorkflowsUnitOfWorkFactory,
    pools: Mapping[str, Pool],
    defaults: NodeDefaults,
    clock: Clock,
    shape_of: Callable[[object], GraphShape],
) -> RegisterWorkflows:
    """Build registration over the process's graph registry."""
    return RegisterWorkflows(uow_factory, pools, defaults, clock, get_builder, shape_of)
