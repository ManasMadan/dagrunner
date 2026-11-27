"""Create the six tables: workflow_versions, runs, run_steps, approvals, schedules, state_history.

Revision ID: 0001
Revises:
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The eleven run states and sixteen events as they were when this revision was written. A
# migration is frozen, so it spells them out rather than importing them; the drift test fails
# if the models and this file ever disagree.
STATES = (
    "'queued', 'ready', 'dispatched', 'running', 'retry_wait', 'awaiting_approval', "
    "'cancelling', 'succeeded', 'failed', 'rejected', 'cancelled'"
)
EVENTS = (
    "'admit', 'dispatch', 'claim', 'hand_off', 'pause_for_approval', 'succeed', "
    "'schedule_retry', 'fail', 'release', 'request_cancel', 'confirm_cancel', 'retry_due', "
    "'approve', 'reject', 'cancel', 'replay'"
)
TRIGGER = (
    "(trigger = 'cron' AND schedule_name IS NOT NULL AND schedule_fire_at IS NOT NULL)"
    " OR (trigger = 'api' AND schedule_name IS NULL AND schedule_fire_at IS NULL)"
)


def upgrade() -> None:
    """Apply this revision."""
    op.create_table(
        "runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workflow_name", sa.Text(), nullable=False),
        sa.Column("workflow_version", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("request_hash", sa.Text(), nullable=True),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("schedule_name", sa.Text(), nullable=True),
        sa.Column("schedule_fire_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pool", sa.Text(), nullable=True),
        sa.Column("segment_nodes", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("segment", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.Text(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_nodes", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column("step_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("progress", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("node_attempts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_request", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("resume", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("traceparent", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            TRIGGER,
            name=op.f("ck_runs_trigger"),
        ),
        sa.CheckConstraint(
            f"state IN ({STATES})",
            name=op.f("ck_runs_state"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
    )
    op.create_index("ix_runs_state_created_at", "runs", ["state", "created_at"], unique=False)
    op.create_index("ix_runs_state_heartbeat_at", "runs", ["state", "heartbeat_at"], unique=False)
    op.create_index("ix_runs_state_retry_at", "runs", ["state", "retry_at"], unique=False)
    op.create_index("ix_runs_workflow_name_state", "runs", ["workflow_name", "state"], unique=False)
    op.create_index(
        "uq_runs_idempotency_key",
        "runs",
        ["tenant_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "uq_runs_schedule_tick",
        "runs",
        ["workflow_name", "schedule_name", "schedule_fire_at"],
        unique=True,
        postgresql_where=sa.text("trigger = 'cron'"),
    )
    op.create_table(
        "schedules",
        sa.Column("workflow_name", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("cron", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("next_fire_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("workflow_name", "name", name=op.f("pk_schedules")),
    )
    op.create_table(
        "workflow_versions",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("graph_hash", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("name", "version", name=op.f("pk_workflow_versions")),
    )
    op.create_table(
        "approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("node", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision IN ('approve', 'reject')", name=op.f("ck_approvals_decision")),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_approvals_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approvals")),
    )
    op.create_index(op.f("ix_approvals_run_id"), "approvals", ["run_id"], unique=False)
    op.create_table(
        "run_steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("node", sa.Text(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("pool", sa.Text(), nullable=False),
        sa.Column("worker_id", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('succeeded', 'failed', 'paused')", name=op.f("ck_run_steps_outcome")
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_run_steps_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_run_steps")),
    )
    op.create_index(op.f("ix_run_steps_run_id"), "run_steps", ["run_id"], unique=False)
    op.create_table(
        "state_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("from_state", sa.Text(), nullable=False),
        sa.Column("to_state", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(f"event IN ({EVENTS})", name=op.f("ck_state_history_event")),
        sa.CheckConstraint(
            f"from_state IN ({STATES})",
            name=op.f("ck_state_history_from_state"),
        ),
        sa.CheckConstraint(
            f"to_state IN ({STATES})",
            name=op.f("ck_state_history_to_state"),
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name=op.f("fk_state_history_run_id_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_state_history")),
    )
    op.create_index(op.f("ix_state_history_run_id"), "state_history", ["run_id"], unique=False)


def downgrade() -> None:
    """Undo this revision. Dropping a table drops its indexes and constraints with it."""
    for table in (
        "state_history",
        "run_steps",
        "approvals",
        "workflow_versions",
        "schedules",
        "runs",
    ):
        op.drop_table(table)
