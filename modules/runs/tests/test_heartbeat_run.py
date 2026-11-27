"""A worker's heartbeat on the run it holds, against a real Postgres."""

from collections.abc import Callable

import pytest

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.types import new_run_id
from modules.runs import RunEvent
from modules.runs.dto.heartbeat_dto import Heartbeat
from modules.runs.runs_module import build_transitioner
from modules.runs.services.heartbeat_run_service import HeartbeatRun
from modules.workflows import UnknownVersion
from tests.support.builders import snapshot
from tests.support.fakes import FakeClock
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]


@pytest.fixture
def runs(uow_factory: Factory, clock: FakeClock) -> RunStates:
    """Runs of workflow `wf`, whose node `a` times out after 300 s and `slot` after 120 s."""
    with uow_factory() as uow:
        uow.workflows.insert(snapshot(), clock.now())
        uow.commit()
    return RunStates(uow_factory, build_transitioner(clock), clock)


@pytest.fixture
def heartbeat(uow_factory: Factory, clock: FakeClock) -> HeartbeatRun:
    """The heartbeat operation on the test's database."""
    return HeartbeatRun(uow_factory, clock)


def test_heartbeat_returns_the_step_start_and_the_shortest_timeout(
    runs: RunStates, heartbeat: HeartbeatRun, clock: FakeClock
) -> None:
    """An owned run gets a fresh heartbeat; the worker learns when the step started and the
    shortest timeout among the nodes running."""
    run = runs.at_nodes(runs.running("wf"), ("a", "slot"))
    started = clock.now()
    clock.advance(5)
    assert heartbeat.execute(run.id, run.segment) == Heartbeat("owned", started, 120.0)
    assert runs.read(run).heartbeat_at == clock.now()


def test_heartbeat_between_nodes_has_no_timeout(runs: RunStates, heartbeat: HeartbeatRun) -> None:
    """With no node running there is no step start and no timeout to watch."""
    run = runs.running("wf")
    assert heartbeat.execute(run.id, run.segment) == Heartbeat("owned", None, None)


def test_heartbeat_says_cancelling_after_a_cancel(
    runs: RunStates, heartbeat: HeartbeatRun, clock: FakeClock
) -> None:
    """A cancel requested in this segment tells the worker to stop the child; no heartbeat."""
    run = runs.fire(runs.running("wf"), RunEvent.REQUEST_CANCEL)
    clock.advance(5)
    assert heartbeat.execute(run.id, run.segment) == Heartbeat("cancelling", None, None)
    assert runs.read(run).heartbeat_at == run.heartbeat_at


def test_heartbeat_says_lost_after_a_takeover(
    runs: RunStates, heartbeat: HeartbeatRun, clock: FakeClock
) -> None:
    """Once another worker claimed a later segment, the old segment's heartbeat is lost."""
    old = runs.running("wf")
    released = runs.fire(old, RunEvent.RELEASE, {"worker_id": None})
    dispatched = runs.fire(released, RunEvent.DISPATCH, {"dispatched_at": clock.now()})
    taken = runs.claimed(dispatched, "w2")
    clock.advance(5)
    assert heartbeat.execute(run_id=old.id, segment=old.segment) == Heartbeat("lost", None, None)
    assert runs.read(old) == taken


def test_heartbeat_says_lost_when_a_later_segment_is_cancelling(
    runs: RunStates, heartbeat: HeartbeatRun, clock: FakeClock
) -> None:
    """A cancel of another worker's segment is not this worker's to act on."""
    old = runs.running("wf")
    released = runs.fire(old, RunEvent.RELEASE, {"worker_id": None})
    dispatched = runs.fire(released, RunEvent.DISPATCH, {"dispatched_at": clock.now()})
    runs.fire(runs.claimed(dispatched, "w2"), RunEvent.REQUEST_CANCEL)
    assert heartbeat.execute(old.id, old.segment) == Heartbeat("lost", None, None)


def test_heartbeat_for_a_run_that_does_not_exist_is_lost(heartbeat: HeartbeatRun) -> None:
    """There is nothing to own."""
    assert heartbeat.execute(new_run_id(), 1) == Heartbeat("lost", None, None)


def test_heartbeat_for_a_run_with_no_snapshot_raises(
    runs: RunStates, heartbeat: HeartbeatRun
) -> None:
    """A running run's pinned version must be registered; one that is not is a bug, not lost."""
    run = runs.running("unregistered")
    with pytest.raises(UnknownVersion):
        heartbeat.execute(run.id, run.segment)
