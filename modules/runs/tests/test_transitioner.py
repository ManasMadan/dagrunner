"""The transitioner and the history listener against a real Postgres."""

from collections.abc import Callable

import pytest
from pydantic import TypeAdapter

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.statemachine import InvalidTransition
from core.types import new_run_id
from modules.runs import Run, RunEvent, RunState, RunsUnitOfWork, StateChange
from modules.runs.runs_module import build_transitioner
from tests.support.builders import new_run
from tests.support.fakes import FakeClock

pytestmark = pytest.mark.integration

JSON_OBJECT = TypeAdapter(dict[str, object])

type Factory = Callable[[], PostgresUnitOfWork]


class Recorder:
    """A state-change listener that keeps what it was told."""

    def __init__(self) -> None:
        """Start with nothing heard."""
        self.changes: list[StateChange] = []

    def on_change(self, uow: RunsUnitOfWork, change: StateChange) -> None:
        """Keep the change."""
        self.changes.append(change)


def insert(uow_factory: Factory, clock: FakeClock) -> Run:
    """Insert one queued run and commit."""
    with uow_factory() as uow:
        run = uow.runs.insert(new_run(), new_run_id(), clock.now())
        uow.commit()
    return run


def read(uow_factory: Factory, run: Run) -> tuple[Run | None, list[StateChange]]:
    """Read a run back with its history."""
    with uow_factory() as uow:
        return uow.runs.get(run.id), list(uow.history.for_run(run.id))


def test_fire_writes_the_state_the_update_and_one_history_row(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """A fired event moves the run, writes its update and history, and tells the listeners."""
    run = insert(uow_factory, clock)
    recorder = Recorder()
    transitioner = build_transitioner(clock, [recorder])
    clock.advance(5)
    with uow_factory() as uow:
        moved = transitioner.fire(
            uow,
            run,
            RunEvent.ADMIT,
            {"pool": "1c0.5m", "segment_nodes": ("a",)},
            detail={"note": "fits"},
        )
        uow.commit()
    assert moved is not None
    assert (moved.state, moved.pool, moved.segment_nodes) == (RunState.READY, "1c0.5m", ("a",))
    change = StateChange(
        run.id, RunEvent.ADMIT, RunState.QUEUED, RunState.READY, clock.now(), {"note": "fits"}
    )
    assert read(uow_factory, run) == (moved, [change])
    assert recorder.changes == [change]


def test_fire_raises_for_a_forbidden_event_and_writes_nothing(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """An event the machine forbids raises before anything is written."""
    run = insert(uow_factory, clock)
    with uow_factory() as uow, pytest.raises(InvalidTransition) as error:
        build_transitioner(clock).fire(uow, run, RunEvent.CLAIM)
    assert (error.value.event, error.value.state) == (RunEvent.CLAIM, RunState.QUEUED)
    assert read(uow_factory, run) == (run, [])


def test_fire_returns_none_when_another_writer_got_there_first(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """Firing on a stale copy of a run changes nothing and records nothing."""
    run = insert(uow_factory, clock)
    transitioner = build_transitioner(clock)
    with uow_factory() as uow:
        admitted = transitioner.fire(uow, run, RunEvent.ADMIT)
        uow.commit()
    with uow_factory() as uow:
        assert transitioner.fire(uow, run, RunEvent.CANCEL) is None  # it still thinks `queued`
        uow.commit()
    stored, history = read(uow_factory, run)
    assert (stored, [c.event for c in history]) == (admitted, [RunEvent.ADMIT])


def test_fire_with_a_stale_segment_changes_nothing(uow_factory: Factory, clock: FakeClock) -> None:
    """A write guarded on an old segment is refused; the current segment's goes through."""
    run = insert(uow_factory, clock)
    transitioner = build_transitioner(clock)
    with uow_factory() as uow:
        ready = transitioner.fire(uow, run, RunEvent.ADMIT)
        assert ready is not None
        dispatched = transitioner.fire(uow, ready, RunEvent.DISPATCH)
        assert dispatched is not None
        running = transitioner.fire(uow, dispatched, RunEvent.CLAIM, {"segment": 2})
        assert running is not None
        uow.commit()
    with uow_factory() as uow:
        assert transitioner.fire(uow, running, RunEvent.SUCCEED, segment=1) is None
        assert transitioner.fire(uow, running, RunEvent.SUCCEED, segment=2) is not None
        uow.commit()
    stored, history = read(uow_factory, run)
    assert stored is not None
    assert stored.state == RunState.SUCCEEDED
    assert [c.event for c in history] == [
        RunEvent.ADMIT,
        RunEvent.DISPATCH,
        RunEvent.CLAIM,
        RunEvent.SUCCEED,
    ]


def test_the_history_row_and_the_state_change_commit_together(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """Without a commit, neither the state change nor its history row is kept."""
    run = insert(uow_factory, clock)
    with uow_factory() as uow:
        assert build_transitioner(clock).fire(uow, run, RunEvent.ADMIT) is not None
        # leaving without a commit rolls back both
    assert read(uow_factory, run) == (run, [])


FIELDS = ("run_event", "from_state", "to_state", "run_id", "workflow", "tenant_id")


def test_each_change_made_is_logged_with_the_run_s_workflow_and_tenant(
    uow_factory: Factory, clock: FakeClock, capsys: pytest.CaptureFixture[str]
) -> None:
    """A change writes one `run_state_changed` line; a change refused writes none."""
    run = insert(uow_factory, clock)
    transitioner = build_transitioner(clock)
    with uow_factory() as uow:
        transitioner.fire(uow, run, RunEvent.ADMIT)
        transitioner.fire(uow, run, RunEvent.CANCEL)  # stale: it still thinks `queued`
        uow.commit()
    lines = [JSON_OBJECT.validate_json(line) for line in capsys.readouterr().out.splitlines()]
    changed = [line for line in lines if line["event"] == "run_state_changed"]
    assert [{key: line[key] for key in FIELDS} for line in changed] == [
        {
            "run_event": "admit",
            "from_state": "queued",
            "to_state": "ready",
            "run_id": str(run.id),
            "workflow": run.workflow_name,
            "tenant_id": str(run.tenant_id),
        }
    ]
