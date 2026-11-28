"""Add runs.segment_attempts, and tie approval requests and decisions to their pause's ID.

`segment_attempts` counts the failures charged to the segment because no node was running.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply this revision. Existing runs start at no such failure; then the default goes."""
    op.add_column(
        "runs", sa.Column("segment_attempts", sa.Integer(), nullable=False, server_default="0")
    )
    op.alter_column("runs", "segment_attempts", server_default=None)
    # A request or decision stored before this revision has no pause ID. It gets "unknown",
    # which no pause has, so its run asks for the approval once more instead of failing to load.
    op.execute(
        "UPDATE runs SET approval_request = approval_request"
        " || jsonb_build_object('interrupt_id', 'unknown')"
        " WHERE approval_request IS NOT NULL AND jsonb_typeof(approval_request) = 'object'"
    )
    op.execute(
        "UPDATE runs SET resume ="
        " jsonb_build_object('interrupt_id', 'unknown', 'decision', resume)"
        " WHERE resume IS NOT NULL AND jsonb_typeof(resume) = 'object'"
    )


def downgrade() -> None:
    """Revert this revision; the pause IDs are dropped from requests and decisions."""
    op.execute(
        "UPDATE runs SET approval_request = approval_request - 'interrupt_id'"
        " WHERE approval_request IS NOT NULL AND jsonb_typeof(approval_request) = 'object'"
    )
    op.execute(
        "UPDATE runs SET resume = resume -> 'decision'"
        " WHERE resume IS NOT NULL AND jsonb_typeof(resume) = 'object'"
    )
    op.drop_column("runs", "segment_attempts")
