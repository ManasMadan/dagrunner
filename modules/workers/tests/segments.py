"""Set up runs for the segment runner's tests: the sample snapshots and a run already claimed.

Claiming is a later operation, so the run is put in `running` straight through the run
repository, the way a claim leaves it.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.types import JsonObject, RunId, new_run_id
from modules.runs import Resume, Run, RunState, RunStep, RunUpdate
from modules.workflows import WorkflowSnapshot
from tests.support.builders import new_run
from tests.support.registration import register_samples

type UowFactory = Callable[[], PostgresUnitOfWork]

NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def sample_snapshot(uow_factory: UowFactory, name: str) -> WorkflowSnapshot:
    """Register the sample workflows and return the snapshot of `name` at version 1."""
    register_samples(uow_factory)
    with uow_factory() as uow:
        snapshot = uow.workflows.get(name, 1)
    assert snapshot is not None
    return snapshot


def store(uow_factory: UowFactory, snapshot: WorkflowSnapshot) -> WorkflowSnapshot:
    """Store a snapshot and return it."""
    with uow_factory() as uow:
        uow.workflows.insert(snapshot, NOW)
        uow.commit()
    return snapshot


def register(uow_factory: UowFactory, name: str, **overrides: object) -> WorkflowSnapshot:
    """Return a sample workflow's registered snapshot, or store a copy with `overrides`."""
    snapshot = sample_snapshot(uow_factory, name)
    return store(uow_factory, replace(snapshot, **overrides)) if overrides else snapshot


def claimed(
    uow_factory: UowFactory,
    snapshot: WorkflowSnapshot,
    graph_input: JsonObject,
    pool: str = "1c0.5m",
) -> Run:
    """Create a run of `snapshot` and put it in `running`, segment 1, at its entry nodes."""
    run_id = new_run_id()
    with uow_factory() as uow:
        uow.runs.insert(
            new_run(
                workflow_name=snapshot.name,
                workflow_version=snapshot.version,
                input=graph_input,
            ),
            run_id,
            NOW,
        )
        uow.commit()
    return next_segment(uow_factory, run_id, pool, snapshot.entry_nodes, from_state=RunState.QUEUED)


def next_segment(
    uow_factory: UowFactory,
    run_id: RunId,
    pool: str,
    nodes: Sequence[str],
    *,
    from_state: RunState = RunState.RUNNING,
    resume: Resume | None = None,
    node_attempts: Mapping[str, int] | None = None,
) -> Run:
    """Claim the run for its next segment on `pool`, starting at `nodes`, as a worker would."""
    with uow_factory() as uow:
        run = uow.runs.get(run_id)
        assert run is not None
        changes: RunUpdate = {
            "segment": run.segment + 1,
            "pool": pool,
            "segment_nodes": tuple(nodes),
            "worker_id": f"worker-{run.segment + 1}",
            "heartbeat_at": NOW,
            "started_at": NOW,
            "resume": resume,
        }
        if node_attempts is not None:
            changes["node_attempts"] = node_attempts
        claimed_run = uow.runs.transition(run_id, from_state, RunState.RUNNING, changes, None)
        uow.commit()
    assert claimed_run is not None
    return claimed_run


def take_over(uow_factory: UowFactory, run_id: RunId) -> None:
    """Have another worker claim the run's next segment, as after a missed heartbeat."""
    run = current(uow_factory, run_id)
    next_segment(uow_factory, run_id, run.pool or "1c0.5m", run.segment_nodes)


def current(uow_factory: UowFactory, run_id: RunId) -> Run:
    """Read the run as it is now."""
    with uow_factory() as uow:
        run = uow.runs.get(run_id)
    assert run is not None
    return run


def steps(uow_factory: UowFactory, run_id: RunId) -> list[RunStep]:
    """Read the run's step rows, oldest first."""
    with uow_factory() as uow:
        return list(uow.steps.for_run(run_id))


class RecordingNodes:
    """Notes what the runner tells its node listener, in order."""

    def __init__(self) -> None:
        """Start with nothing heard."""
        self.heard: list[str] = []

    def node_started(self, run: Run, node: str) -> None:
        """Note the start."""
        self.heard.append(f"start {node}")

    def node_finished(self, run: Run, node: str, *, failed: bool) -> None:
        """Note the finish, and whether it failed."""
        self.heard.append(f"{'fail' if failed else 'finish'} {node}")

    def close(self) -> None:
        """Note the end of the segment."""
        self.heard.append("close")
