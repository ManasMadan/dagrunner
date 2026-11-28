"""Waking runs whose retry time has come, against a real Postgres with the samples registered."""

from collections.abc import Callable
from datetime import timedelta

import pytest
from structlog.testing import capture_logs

from apps.postgres_unit_of_work import PostgresUnitOfWork
from modules.runs import Run, RunEvent, RunState
from modules.runs.runs_module import build_transitioner
from modules.runs.services.retry_due_runs_service import RetryDueRuns
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]


class Harness:
    """`RetryDueRuns` on the samples, with its dispatch calls counted."""

    def __init__(self, uow_factory: Factory, clock: FakeClock) -> None:
        """Register the samples and build the operation."""
        register_samples(uow_factory, clock)
        self.clock = clock
        self.dispatches = 0
        self.runs = RunStates(uow_factory, build_transitioner(clock), clock)
        self.retry_due = RetryDueRuns(uow_factory, build_transitioner(clock), clock, self.dispatch)

    def dispatch(self) -> None:
        """Count a dispatch."""
        self.dispatches += 1

    def waiting(self, delay_s: float) -> Run:
        """A run whose node failed, due to retry `delay_s` from now."""
        retry_at = self.clock.now() + timedelta(seconds=delay_s)
        return self.runs.fire(self.runs.running(), RunEvent.SCHEDULE_RETRY, {"retry_at": retry_at})


@pytest.fixture
def h(uow_factory: Factory, clock: FakeClock) -> Harness:
    """The harness on the test's database."""
    return Harness(uow_factory, clock)


def test_a_due_retry_becomes_ready_and_is_dispatched(h: Harness) -> None:
    """At its retry time the run is `ready` with no retry time, and a dispatch is asked for."""
    run = h.waiting(1.0)
    h.clock.advance(1.0)
    assert h.retry_due.execute() == 1
    ready = h.runs.read(run)
    assert (ready.state, ready.retry_at, h.dispatches) == (RunState.READY, None, 1)
    assert h.runs.events(ready)[-1] == "retry_due"


def test_a_retry_that_is_not_due_yet_waits(h: Harness) -> None:
    """Before its retry time the run stays in `retry_wait` and nothing is dispatched."""
    run = h.waiting(1.0)
    h.clock.advance(0.5)
    assert h.retry_due.execute() == 0
    assert (h.runs.read(run).state, h.dispatches) == (RunState.RETRY_WAIT, 0)


def test_a_failed_dispatch_is_logged_and_the_run_stays_ready(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """Dispatching comes after the commit; the backup job dispatches if it fails here."""

    def broken() -> None:
        raise RuntimeError("no dispatch")

    h = Harness(uow_factory, clock)
    run = h.waiting(1.0)
    clock.advance(1.0)
    retry_due = RetryDueRuns(uow_factory, build_transitioner(clock), clock, broken)
    with capture_logs() as logs:
        assert retry_due.execute() == 1
    assert h.runs.read(run).state is RunState.READY
    assert [e["event"] for e in logs] == ["run_state_changed", "dispatch_after_retry_due_failed"]
