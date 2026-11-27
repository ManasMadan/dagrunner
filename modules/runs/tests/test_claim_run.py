"""Claiming a dispatched run for a worker, against a real Postgres."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.types import new_run_id
from modules.runs import DispatchedWithoutTime, RunEvent, RunState
from modules.runs.runs_module import build_transitioner
from modules.runs.services.claim_run_service import ClaimRun
from tests.support.fakes import FakeClock
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]


@pytest.fixture
def runs(uow_factory: Factory, clock: FakeClock) -> RunStates:
    """Runs walked through the machine on the test's database."""
    return RunStates(uow_factory, build_transitioner(clock), clock)


@pytest.fixture
def claim(uow_factory: Factory, clock: FakeClock) -> ClaimRun:
    """The claim operation on the test's database."""
    return ClaimRun(uow_factory, build_transitioner(clock), clock)


def test_claim_takes_a_dispatched_run(runs: RunStates, claim: ClaimRun, clock: FakeClock) -> None:
    """A claim moves the run to `running` in segment 1 and records the worker and times."""
    run = runs.dispatched()
    clock.advance(7)
    claimed = claim.execute(run.id, "w1", "1c0.5m")
    assert claimed is not None
    assert (claimed.state, claimed.segment, claimed.worker_id) == (RunState.RUNNING, 1, "w1")
    assert (claimed.heartbeat_at, claimed.started_at) == (clock.now(), clock.now())
    assert runs.read(run) == claimed
    last = runs.history(run)[-1]
    assert (last.event, last.detail) == (RunEvent.CLAIM, {"worker_id": "w1", "queue_wait_s": 7.0})


def test_a_second_claim_keeps_the_first_started_at(
    runs: RunStates, claim: ClaimRun, clock: FakeClock
) -> None:
    """The run started at its first claim; a later segment's claim does not move that."""
    run = runs.dispatched()
    first = claim.execute(run.id, "w1", "1c0.5m")
    assert first is not None
    clock.advance(60)
    back = runs.fire(first, RunEvent.HAND_OFF, {"pool": "1c0.5m", "segment_nodes": ("b",)})
    runs.fire(back, RunEvent.DISPATCH, {"dispatched_at": clock.now()})
    second = claim.execute(run.id, "w2", "1c0.5m")
    assert second is not None
    assert (second.segment, second.worker_id) == (2, "w2")
    assert (second.started_at, second.heartbeat_at) == (first.started_at, clock.now())


def test_a_run_that_is_not_dispatched_cannot_be_claimed(runs: RunStates, claim: ClaimRun) -> None:
    """A queued run, or one already claimed, is not claimed again and does not change."""
    queued = runs.queued()
    running = runs.running()
    assert claim.execute(queued.id, "w1", "1c0.5m") is None
    assert claim.execute(running.id, "w2", "1c0.5m") is None
    assert (runs.read(queued), runs.read(running)) == (queued, running)


def test_a_run_that_does_not_exist_cannot_be_claimed(claim: ClaimRun) -> None:
    """A message naming no run is stale like any other: there is nothing to claim."""
    assert claim.execute(new_run_id(), "w1", "1c0.5m") is None


def test_a_late_message_on_another_pools_queue_cannot_claim(
    runs: RunStates, claim: ClaimRun
) -> None:
    """A copy of a message left on a pool the run has since left cannot claim it."""
    run = runs.dispatched("two_pools", pool="2c2m", nodes=("heavy",))
    assert claim.execute(run.id, "w1", "1c0.5m") is None
    assert runs.read(run) == run
    assert runs.events(run) == ["admit", "dispatch"]


def test_of_two_claims_one_wins(runs: RunStates, claim: ClaimRun) -> None:
    """Two workers claiming one run at once: exactly one gets it, for segment 1."""
    run = runs.dispatched()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(claim.execute, run.id, worker, "1c0.5m") for worker in ("w1", "w2")]
        results = [future.result() for future in futures]
    won = [result for result in results if result is not None]
    assert len(won) == 1
    assert won[0].segment == 1
    assert runs.read(run) == won[0]
    assert runs.events(run) == ["admit", "dispatch", "claim"]


def test_a_dispatched_run_with_no_dispatch_time_is_refused(
    runs: RunStates, claim: ClaimRun
) -> None:
    """Every dispatch sets `dispatched_at`, so a dispatched run without one is a bug, not a
    default: the claim raises and leaves the run as it was."""
    ready = runs.fire(runs.queued(), RunEvent.ADMIT, {"pool": "1c0.5m", "segment_nodes": ("a",)})
    run = runs.fire(ready, RunEvent.DISPATCH)
    with pytest.raises(DispatchedWithoutTime):
        claim.execute(run.id, "w1", "1c0.5m")
    assert runs.read(run) == run
