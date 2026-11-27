"""The interface of the `approvals` table."""

from collections.abc import Sequence
from typing import Protocol

from core.types import RunId
from modules.runs.dto.approval_record_dto import ApprovalRecord


class ApprovalRepository(Protocol):
    """The `approvals` table: one record per decided gate."""

    def append(self, record: ApprovalRecord) -> None:
        """Add a record."""
        ...

    def for_run(self, run_id: RunId) -> Sequence[ApprovalRecord]:
        """Read a run's records, oldest first."""
        ...
