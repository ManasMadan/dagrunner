"""The unit of work the runs module reads: runs, their records and the workflow snapshots."""

from collections.abc import Callable
from typing import Protocol

from core.database import UnitOfWork
from modules.runs.protocols.approval_repository_protocol import ApprovalRepository
from modules.runs.protocols.history_repository_protocol import HistoryRepository
from modules.runs.protocols.run_repository_protocol import RunRepository
from modules.runs.protocols.run_step_repository_protocol import RunStepRepository
from modules.workflows.protocols import WorkflowRepository


class RunsUnitOfWork(UnitOfWork, Protocol):
    """One transaction over the runs, their steps, approvals and history, and the snapshots.

    The `graph` and `workers` modules read through it too, and a module whose operations hand
    their unit of work to the transitioner extends it.
    """

    @property
    def runs(self) -> RunRepository:
        """The runs."""
        ...

    @property
    def steps(self) -> RunStepRepository:
        """The run steps."""
        ...

    @property
    def approvals(self) -> ApprovalRepository:
        """The approval records."""
        ...

    @property
    def history(self) -> HistoryRepository:
        """The state history."""
        ...

    @property
    def workflows(self) -> WorkflowRepository:
        """The workflow snapshots."""
        ...


type RunsUnitOfWorkFactory = Callable[[], RunsUnitOfWork]
