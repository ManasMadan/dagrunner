"""The `state_history` table."""

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.database.json_codec import JSON_OBJECT, dump
from core.types import RunId
from modules.runs.dto.state_change_dto import StateChange
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState
from modules.runs.models.state_history_model import StateHistoryModel


class PostgresHistoryRepository:
    """The record of every event fired on a run, read and written through one session."""

    def __init__(self, session: Session) -> None:
        """Use `session`, which the unit of work owns."""
        self._session = session

    def append(self, record: StateChange) -> None:
        """Add a record under a fresh UUIDv7, so records sort in the order they were written."""
        self._session.add(
            StateHistoryModel(
                id=uuid.uuid7(),
                run_id=record.run_id,
                event=record.event,
                from_state=record.from_state,
                to_state=record.to_state,
                at=record.at,
                detail=dump(JSON_OBJECT, record.detail),
            )
        )
        self._session.flush()

    def for_run(self, run_id: RunId) -> Sequence[StateChange]:
        """Read a run's records in the order they were written."""
        query = (
            select(StateHistoryModel)
            .where(StateHistoryModel.run_id == run_id)
            .order_by(StateHistoryModel.id)
        )
        return [
            StateChange(
                run_id=RunId(row.run_id),
                event=RunEvent(row.event),
                from_state=RunState(row.from_state),
                to_state=RunState(row.to_state),
                at=row.at,
                detail=JSON_OBJECT.validate_python(row.detail),
            )
            for row in self._session.scalars(query)
        ]
