"""Failing the segments of workers that stopped heartbeating, against a real Postgres."""

from collections.abc import Callable

import pytest

from apps.postgres_unit_of_work import PostgresUnitOfWork
from modules.retry import ExponentialBackoff
from modules.runs import CompleteSegment, RunEvent, RunState
from modules.runs.runs_module import build_transitioner
from modules.workers.services.reap_dead_workers_service import ReapDeadWorkers
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]

HEARTBEAT_TIMEOUT_S = 30.0
RESULT_MAX_BYTES = 262144


class Harness:
    """`ReapDeadWorkers` over a real `CompleteSegment`, with admit and dispatch recorded."""

    def __init__(self, uow_factory: Factory, clock: FakeClock) -> None:
        """Register the samples and build the operation."""
        register_samples(uow_factory, clock)
        self.clock = clock
        self.calls: list[str] = []
        self.runs = RunStates(uow_factory, build_transitioner(clock), clock)
        complete = CompleteSegment(
            uow_factory,
            build_transitioner(clock),
            ExponentialBackoff(rand=lambda: 1.0),
            clock,
            RESULT_MAX_BYTES,
            lambda: self.calls.append("dispatch"),
            self.admit,
        )
        self.reap = ReapDeadWorkers(uow_factory, clock, HEARTBEAT_TIMEOUT_S, complete)

    def admit(self, workflow_name: str) -> None:
        """Record an admission for the workflow."""
        self.calls.append(f"admit:{workflow_name}")


@pytest.fixture
def h(uow_factory: Factory, clock: FakeClock) -> Harness:
    """The harness on the test's database."""
    return Harness(uow_factory, clock)


def test_a_silent_worker_costs_the_node_an_attempt(h: Harness) -> None:
    """After 31 s without a heartbeat the node fails as `worker_lost` and the run waits."""
    run = h.runs.at_nodes(h.runs.running(), ("b",))
    h.clock.advance(31)
    assert h.reap.execute() == 1
    lost = h.runs.read(run)
    assert lost.error is not None
    assert (lost.state, lost.error.type, lost.error.permanent, lost.node_attempts) == (
        RunState.RETRY_WAIT,
        "worker_lost",
        False,
        {"b": 1},
    )
    assert h.calls == ["dispatch"]


def test_a_silent_worker_on_a_cancelling_run_ends_it_cancelled(h: Harness) -> None:
    """A cancel the dead worker never confirmed is confirmed for it, and the slot freed."""
    run = h.runs.fire(h.runs.running(), RunEvent.REQUEST_CANCEL)
    h.clock.advance(31)
    assert h.reap.execute() == 1
    assert h.runs.read(run).state is RunState.CANCELLED
    assert h.calls == ["dispatch", "admit:linear"]


def test_a_fresh_heartbeat_is_left_alone(h: Harness) -> None:
    """A heartbeat 29 s old is within the timeout: nothing changes."""
    run = h.runs.running()
    h.clock.advance(29)
    assert h.reap.execute() == 0
    assert (h.runs.read(run).state, h.calls) == (RunState.RUNNING, [])


def test_a_run_whose_completion_raises_does_not_stop_the_others(h: Harness) -> None:
    """A broken stale run is logged and passed over; the dead worker behind it is still reaped.

    A run with no nodes to charge makes `CompleteSegment` raise. It went silent first, so it
    sorts ahead of the healthy run and would stop the pass if the failure were not contained.
    """
    broken = h.runs.running(nodes=())
    h.clock.advance(1)
    healthy = h.runs.at_nodes(h.runs.running(), ("b",))
    h.clock.advance(31)
    assert h.reap.execute() == 1
    assert (h.runs.read(broken).state, h.runs.read(healthy).state) == (
        RunState.RUNNING,
        RunState.RETRY_WAIT,
    )
