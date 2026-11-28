"""The `approvals` table."""

from collections.abc import Sequence
from typing import Literal

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.database.json_codec import JSON_OBJECT, OPTIONAL_JSON_OBJECT, dump
from core.types import RunId
from modules.runs.dto.approval_record_dto import ApprovalRecord
from modules.runs.models.approval_model import ApprovalModel

DECISION = TypeAdapter[Literal["approve", "reject"]](Literal["approve", "reject"])


class PostgresApprovalRepository:
    """The record of every decided gate, read and written through one session."""

    def __init__(self, session: Session) -> None:
        """Use `session`, which the unit of work owns."""
        self._session = session

    def append(self, record: ApprovalRecord) -> None:
        """Add a record."""
        self._session.add(
            ApprovalModel(
                id=record.id,
                run_id=record.run_id,
                node=record.node,
                payload=dump(JSON_OBJECT, record.payload),
                decision=record.decision,
                decided_by=record.decided_by,
                comment=record.comment,
                response=dump(OPTIONAL_JSON_OBJECT, record.response),
                requested_at=record.requested_at,
                decided_at=record.decided_at,
            )
        )
        self._session.flush()

    def for_run(self, run_id: RunId) -> Sequence[ApprovalRecord]:
        """Read a run's records in the order they were written."""
        query = (
            select(ApprovalModel).where(ApprovalModel.run_id == run_id).order_by(ApprovalModel.id)
        )
        return [
            ApprovalRecord(
                id=row.id,
                run_id=RunId(row.run_id),
                node=row.node,
                payload=JSON_OBJECT.validate_python(row.payload),
                decision=DECISION.validate_python(row.decision),
                decided_by=row.decided_by,
                comment=row.comment,
                response=OPTIONAL_JSON_OBJECT.validate_python(row.response),
                requested_at=row.requested_at,
                decided_at=row.decided_at,
            )
            for row in self._session.scalars(query)
        ]
