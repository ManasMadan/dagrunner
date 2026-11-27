"""The `schedules` table."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from core.database.json_codec import JSON_OBJECT, dump
from core.types import TenantId
from modules.workflows.dto.schedule_dto import Schedule
from modules.workflows.models.schedule_model import ScheduleModel


def to_schedule(row: ScheduleModel) -> Schedule:
    """Turn a row into the DTO."""
    return Schedule(
        workflow_name=row.workflow_name,
        name=row.name,
        cron=row.cron,
        tenant_id=TenantId(row.tenant_id),
        input=JSON_OBJECT.validate_python(row.input),
        next_fire_at=row.next_fire_at,
    )


class PostgresScheduleRepository:
    """The live schedule entries, read and written through one session."""

    def __init__(self, session: Session) -> None:
        """Use `session`, which the unit of work owns."""
        self._session = session

    def for_workflow(self, name: str) -> Sequence[Schedule]:
        """Read a workflow's entries, by name."""
        query = (
            select(ScheduleModel)
            .where(ScheduleModel.workflow_name == name)
            .order_by(ScheduleModel.name)
        )
        rows = self._session.scalars(query, execution_options={"populate_existing": True})
        return [to_schedule(row) for row in rows]

    def upsert(self, schedule: Schedule) -> None:
        """Create the entry or replace what is stored under its key."""
        self._session.merge(
            ScheduleModel(
                workflow_name=schedule.workflow_name,
                name=schedule.name,
                cron=schedule.cron,
                tenant_id=schedule.tenant_id,
                input=dump(JSON_OBJECT, schedule.input),
                next_fire_at=schedule.next_fire_at,
            )
        )
        self._session.flush()

    def delete(self, workflow_name: str, name: str) -> None:
        """Remove an entry."""
        self._session.execute(
            delete(ScheduleModel).where(
                ScheduleModel.workflow_name == workflow_name, ScheduleModel.name == name
            )
        )

    def select_due(self, now: datetime, limit: int) -> Sequence[Schedule]:
        """Lock the entries due by `now`, earliest first, skipping rows another writer holds."""
        query = (
            select(ScheduleModel)
            .where(ScheduleModel.next_fire_at <= now)
            .order_by(ScheduleModel.next_fire_at, ScheduleModel.workflow_name, ScheduleModel.name)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = self._session.scalars(query, execution_options={"populate_existing": True})
        return [to_schedule(row) for row in rows]

    def set_next_fire(self, workflow_name: str, name: str, at: datetime) -> None:
        """Move an entry's next fire time."""
        self._session.execute(
            update(ScheduleModel)
            .where(ScheduleModel.workflow_name == workflow_name, ScheduleModel.name == name)
            .values(next_fire_at=at)
        )
