"""The `runs` table."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, Integer, Text, Uuid, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import SchemaItem

from core.database.base_model import Base, Timestamp, one_of
from modules.runs.enums.run_state import RunState

# The repository reads these names off a unique violation to say which duplicate it was.
IDEMPOTENCY_INDEX = "uq_runs_idempotency_key"
SCHEDULE_TICK_INDEX = "uq_runs_schedule_tick"


class RunModel(Base):
    """One run. `state` changes only through a guarded update for a named event.

    JSON columns are typed `object` because what comes out of a JSONB column is unchecked;
    `run_codecs.py` parses each one into its DTO on the way out.
    """

    __tablename__ = "runs"
    __table_args__: tuple[SchemaItem, ...] = (
        CheckConstraint(one_of("state", RunState), name="state"),
        # A cron run names its schedule entry and tick; an API run has neither. This is what
        # lets the unique tick index below hold exactly one run per tick.
        CheckConstraint(
            "(trigger = 'cron' AND schedule_name IS NOT NULL AND schedule_fire_at IS NOT NULL)"
            " OR (trigger = 'api' AND schedule_name IS NULL AND schedule_fire_at IS NULL)",
            name="trigger",
        ),
        Index(
            IDEMPOTENCY_INDEX,
            "tenant_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            SCHEDULE_TICK_INDEX,
            "workflow_name",
            "schedule_name",
            "schedule_fire_at",
            unique=True,
            postgresql_where=text("trigger = 'cron'"),
        ),
        Index("ix_runs_state_created_at", "state", "created_at"),
        Index("ix_runs_workflow_name_state", "workflow_name", "state"),
        Index("ix_runs_state_retry_at", "state", "retry_at"),
        Index("ix_runs_state_heartbeat_at", "state", "heartbeat_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workflow_name: Mapped[str] = mapped_column(Text, nullable=False)
    workflow_version: Mapped[int] = mapped_column(Integer, nullable=False)
    tenant_id: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    input: Mapped[object] = mapped_column(JSONB, nullable=False)
    result: Mapped[object] = mapped_column(JSONB, nullable=True)
    error: Mapped[object] = mapped_column(JSONB, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    trigger: Mapped[str] = mapped_column(Text, nullable=False)
    schedule_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    schedule_fire_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    pool: Mapped[str | None] = mapped_column(Text, nullable=True)
    segment_nodes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    segment: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    current_nodes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    step_started_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    progress: Mapped[object] = mapped_column(JSONB, nullable=True)
    node_attempts: Mapped[object] = mapped_column(JSONB, nullable=False)
    segment_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    retry_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    approval_request: Mapped[object] = mapped_column(JSONB, nullable=True)
    resume: Mapped[object] = mapped_column(JSONB, nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    traceparent: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(Timestamp, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(Timestamp, nullable=True)
