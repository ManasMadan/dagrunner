"""The unit of work the workflows module reads: snapshots and schedules."""

from collections.abc import Callable
from typing import Protocol

from core.database import UnitOfWork
from modules.workflows.protocols.schedule_repository_protocol import ScheduleRepository
from modules.workflows.protocols.workflow_repository_protocol import WorkflowRepository


class WorkflowsUnitOfWork(UnitOfWork, Protocol):
    """One transaction over the workflow snapshots and the schedule entries."""

    @property
    def workflows(self) -> WorkflowRepository:
        """The workflow snapshots."""
        ...

    @property
    def schedules(self) -> ScheduleRepository:
        """The schedule entries."""
        ...


type WorkflowsUnitOfWorkFactory = Callable[[], WorkflowsUnitOfWork]
