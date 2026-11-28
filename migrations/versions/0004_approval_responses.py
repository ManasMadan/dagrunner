"""Add approvals.response, and give every stored decision an empty response.

An approver can now send a JSON object with an approve for the paused node to read. The node's
decision type requires the key, so a decision stored before this revision gets `null` instead of
failing the run when it resumes.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply this revision."""
    op.add_column(
        "approvals",
        sa.Column("response", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.execute(
        "UPDATE runs SET resume = jsonb_set(resume, '{decision,response}', 'null')"
        " WHERE resume IS NOT NULL AND jsonb_typeof(resume -> 'decision') = 'object'"
        " AND NOT resume -> 'decision' ? 'response'"
    )


def downgrade() -> None:
    """Revert this revision; responses are dropped from approvals and stored decisions."""
    op.execute(
        "UPDATE runs SET resume = resume #- '{decision,response}'"
        " WHERE resume IS NOT NULL AND jsonb_typeof(resume -> 'decision') = 'object'"
    )
    op.drop_column("approvals", "response")
