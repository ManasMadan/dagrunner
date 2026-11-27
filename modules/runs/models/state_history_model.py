"""The `state_history` table."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import SchemaItem

from core.database.base_model import Base, Timestamp, one_of
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState
from modules.runs.models.run_model import RunModel


class StateHistoryModel(Base):
    """One event fired on a run."""

    __tablename__ = "state_history"
    __table_args__: tuple[SchemaItem, ...] = (
        CheckConstraint(one_of("event", RunEvent), name="event"),
        CheckConstraint(one_of("from_state", RunState), name="from_state"),
        CheckConstraint(one_of("to_state", RunState), name="to_state"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey(RunModel.id), index=True, nullable=False)
    event: Mapped[str] = mapped_column(Text, nullable=False)
    from_state: Mapped[str] = mapped_column(Text, nullable=False)
    to_state: Mapped[str] = mapped_column(Text, nullable=False)
    at: Mapped[datetime] = mapped_column(Timestamp, nullable=False)
    detail: Mapped[object] = mapped_column(JSONB, nullable=False)
