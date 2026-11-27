"""The `run_steps` table."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import SchemaItem

from core.database.base_model import Base, Timestamp, one_of
from modules.runs.enums.step_outcome import StepOutcome
from modules.runs.models.run_model import RunModel


class RunStepModel(Base):
    """The record of one node having run once."""

    __tablename__ = "run_steps"
    __table_args__: tuple[SchemaItem, ...] = (
        CheckConstraint(one_of("outcome", StepOutcome), name="outcome"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey(RunModel.id), index=True, nullable=False)
    node: Mapped[str] = mapped_column(Text, nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[object] = mapped_column(JSONB, nullable=True)
    pool: Mapped[str] = mapped_column(Text, nullable=False)
    worker_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    finished_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False)
