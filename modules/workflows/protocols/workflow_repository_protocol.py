"""The interface of the workflow snapshots."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot


class WorkflowRepository(Protocol):
    """The `workflow_versions` table. A snapshot is written once and never changed."""

    def get(self, name: str, version: int) -> WorkflowSnapshot | None:
        """Read one version of a workflow."""
        ...

    def latest(self, name: str) -> WorkflowSnapshot | None:
        """Read the highest version of a workflow."""
        ...

    def insert(self, snapshot: WorkflowSnapshot, now: datetime) -> None:
        """Store a new version."""
        ...

    def all(self) -> Sequence[WorkflowSnapshot]:
        """Read every version of every workflow, by name and then version."""
        ...
