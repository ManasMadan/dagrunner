"""The `schedules` table."""

from datetime import datetime

from sqlalchemy import Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.database.base_model import Base, Timestamp


class ScheduleModel(Base):
    """A live schedule entry, keyed by workflow and entry name across versions."""

    __tablename__ = "schedules"

    workflow_name: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    cron: Mapped[str] = mapped_column(Text, nullable=False)
    tenant_id: Mapped[str] = mapped_column(Text, nullable=False)
    input: Mapped[object] = mapped_column(JSONB, nullable=False)
    next_fire_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False)
