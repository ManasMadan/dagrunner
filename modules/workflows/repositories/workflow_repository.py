"""The `workflow_versions` table."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot
from modules.workflows.models.workflow_version_model import WorkflowVersionModel
from modules.workflows.repositories.snapshot_codec import dump_settings, load_snapshot


def to_snapshot(row: WorkflowVersionModel) -> WorkflowSnapshot:
    """Turn a row into the DTO."""
    return load_snapshot(row.name, row.version, row.settings, row.graph_hash, row.content_hash)


class PostgresWorkflowRepository:
    """The workflow snapshots, read and written through one session."""

    def __init__(self, session: Session) -> None:
        """Use `session`, which the unit of work owns."""
        self._session = session

    def get(self, name: str, version: int) -> WorkflowSnapshot | None:
        """Read one version of a workflow."""
        row = self._session.get(WorkflowVersionModel, (name, version))
        return None if row is None else to_snapshot(row)

    def latest(self, name: str) -> WorkflowSnapshot | None:
        """Read the highest version of a workflow."""
        query = (
            select(WorkflowVersionModel)
            .where(WorkflowVersionModel.name == name)
            .order_by(WorkflowVersionModel.version.desc())
            .limit(1)
        )
        row = self._session.scalars(query).one_or_none()
        return None if row is None else to_snapshot(row)

    def insert(self, snapshot: WorkflowSnapshot, now: datetime) -> None:
        """Store a new version."""
        self._session.add(
            WorkflowVersionModel(
                name=snapshot.name,
                version=snapshot.version,
                settings=dump_settings(snapshot),
                graph_hash=snapshot.graph_hash,
                content_hash=snapshot.content_hash,
                loaded_at=now,
            )
        )
        self._session.flush()

    def all(self) -> Sequence[WorkflowSnapshot]:
        """Read every version of every workflow, by name and then version."""
        query = select(WorkflowVersionModel).order_by(
            WorkflowVersionModel.name, WorkflowVersionModel.version
        )
        return [to_snapshot(row) for row in self._session.scalars(query)]
