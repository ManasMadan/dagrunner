"""The workflow snapshot a run is pinned to."""

from modules.runs.dto.run_dto import Run
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWork
from modules.workflows import UnknownVersion, WorkflowSnapshot


def pinned_snapshot(uow: RunsUnitOfWork, run: Run) -> WorkflowSnapshot:
    """Return the snapshot of the run's workflow version.

    A run is only ever created on a registered version and snapshots are never deleted, so a
    missing one is a bug and raises `UnknownVersion` rather than being passed over.
    """
    snapshot = uow.workflows.get(run.workflow_name, run.workflow_version)
    if snapshot is None:
        raise UnknownVersion(run.workflow_name, run.workflow_version)
    return snapshot
