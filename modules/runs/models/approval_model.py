"""The `approvals` table."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import SchemaItem

from core.database.base_model import Base, Timestamp
from modules.runs.models.run_model import RunModel


class ApprovalModel(Base):
    """The record of a decided approval gate."""

    __tablename__ = "approvals"
    __table_args__: tuple[SchemaItem, ...] = (
        CheckConstraint("decision IN ('approve', 'reject')", name="decision"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey(RunModel.id), index=True, nullable=False)
    node: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[object] = mapped_column(JSONB, nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by: Mapped[str] = mapped_column(Text, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    response: Mapped[object] = mapped_column(JSONB, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False)
