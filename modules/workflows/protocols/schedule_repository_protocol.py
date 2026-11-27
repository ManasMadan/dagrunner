"""The interface of the schedule entries."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from modules.workflows.dto.schedule_dto import Schedule


class ScheduleRepository(Protocol):
    """The `schedules` table, keyed by workflow name and schedule name across versions."""

    def for_workflow(self, name: str) -> Sequence[Schedule]:
        """Read a workflow's schedule entries, by name."""
        ...

    def upsert(self, schedule: Schedule) -> None:
        """Create the entry or replace what is stored under its key."""
        ...

    def delete(self, workflow_name: str, name: str) -> None:
        """Remove an entry."""
        ...

    def select_due(self, now: datetime, limit: int) -> Sequence[Schedule]:
        """Lock the entries whose fire time has come, skipping rows another writer holds."""
        ...

    def set_next_fire(self, workflow_name: str, name: str, at: datetime) -> None:
        """Move an entry's next fire time."""
        ...
