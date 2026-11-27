"""The interfaces of the workflows module."""

from modules.workflows.protocols.schedule_repository_protocol import ScheduleRepository
from modules.workflows.protocols.workflow_repository_protocol import WorkflowRepository
from modules.workflows.protocols.workflows_unit_of_work_protocol import (
    WorkflowsUnitOfWork,
    WorkflowsUnitOfWorkFactory,
)

__all__ = [
    "ScheduleRepository",
    "WorkflowRepository",
    "WorkflowsUnitOfWork",
    "WorkflowsUnitOfWorkFactory",
]
