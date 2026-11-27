"""The interface the workflows listing reads registered versions through."""

from collections.abc import Sequence
from typing import Protocol

from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot


class WorkflowCatalog(Protocol):
    """Lists what has been registered; it never changes anything."""

    def workflows(self) -> Sequence[WorkflowSnapshot]:
        """Read every registered version of every workflow, by name and then version."""
        ...
