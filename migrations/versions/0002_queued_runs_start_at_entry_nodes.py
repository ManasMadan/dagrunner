"""Give every queued run the entry nodes of its version as the nodes its segment starts at.

A run now gets its `segment_nodes` when it is created, and admission only picks the pool for
them, so a replayed run can go back through admission and keep the node it failed at. A run
queued before that change has none yet, and admission would refuse it on every pass; this fills
them in from the run's pinned snapshot.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Apply this revision."""
    op.execute(
        """
        UPDATE runs SET segment_nodes = ARRAY(
            SELECT jsonb_array_elements_text(workflow_versions.settings -> 'entry_nodes')
        )
        FROM workflow_versions
        WHERE runs.state = 'queued'
          AND runs.segment_nodes = '{}'
          AND workflow_versions.name = runs.workflow_name
          AND workflow_versions.version = runs.workflow_version
        """
    )


def downgrade() -> None:
    """Leave the rows as they are: under the old code admission overwrites the nodes anyway."""
