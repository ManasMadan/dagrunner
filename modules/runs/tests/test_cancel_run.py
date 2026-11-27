"""Cancelling a run, against a real Postgres with the sample workflows registered."""

from collections.abc import Callable

import pytest

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.statemachine import InvalidTransition
from core.types import new_run_id
from modules.runs import Run, RunEvent, RunNotFound, RunState
from modules.runs.runs_module import build_transitioner
from modules.runs.services.cancel_run_service import CancelRun
from tests.support.after_commit import AfterCommitCalls, broken
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]

Q, RD, D, R, RW, AA, C, S, F, RJ, CD = (
    RunState.QUEUED,
    RunState.READY,
    RunState.DISPATCHED,
    RunState.RUNNING,
    RunState.RETRY_WAIT,
    RunState.AWAITING_APPROVAL,
    RunState.CANCELLING,
    RunState.SUCCEEDED,
    RunState.FAILED,
    RunState.REJECTED,
    RunState.CANCELLED,
)


class Harness:
    """`CancelRun` with what a test needs beside it."""

    def __init__(self, uow_factory: Factory, clock: FakeClock) -> None:
        """Register the samples and build the operation with a recording admit."""
        register_samples(uow_factory, clock)
        self.uow_factory = uow_factory
        self.clock = clock
        self.runs = RunStates(uow_factory, build_transitioner(clock), clock)
        self.calls = AfterCommitCalls(uow_factory)
        self.cancel = CancelRun(uow_factory, build_transitioner(clock), clock, self.calls.admit)

    def in_state(self, state: RunState) -> Run:
        """A `gated` run walked to `state` by the events the platform fires."""
        if state is Q:
            return self.runs.queued("gated")
        if state is RD:
            return self.runs.fire(
                self.runs.queued("gated"),
                RunEvent.ADMIT,
                {"pool": "1c0.5m", "segment_nodes": ("a",)},
            )
        if state is D:
            return self.runs.dispatched("gated")
        if state is AA:
            return self.runs.paused()
        if state is RJ:
            return self.runs.fire(self.runs.paused(), RunEvent.REJECT)
        running = self.runs.running("gated")
        event = {
            R: None,
            RW: RunEvent.SCHEDULE_RETRY,
            C: RunEvent.REQUEST_CANCEL,
            S: RunEvent.SUCCEED,
            F: RunEvent.FAIL,
            CD: RunEvent.REQUEST_CANCEL,
        }[state]
        run = running if event is None else self.runs.fire(running, event)
        return self.runs.fire(run, RunEvent.CONFIRM_CANCEL) if state is CD else run


@pytest.fixture
def h(uow_factory: Factory, clock: FakeClock) -> Harness:
    """The harness on the test's database."""
    return Harness(uow_factory, clock)


def test_cancel_of_a_running_run_asks_the_worker_to_stop(h: Harness) -> None:
    """A running run moves to `cancelling`; the worker confirms once its child has stopped."""
    running = h.in_state(R)
    run = h.cancel.execute(running.id)
    assert (run.state, run.finished_at, run.segment) == (C, None, running.segment)
    assert h.runs.read(run) == run
    assert h.runs.events(run)[-1] == "request_cancel"


@pytest.mark.parametrize("state", [Q, RD, D, RW, AA])
def test_cancel_of_a_run_that_is_not_running_ends_it_at_once(h: Harness, state: RunState) -> None:
    """No worker holds the run, so it is cancelled straight away."""
    run = h.cancel.execute(h.in_state(state).id)
    assert (run.state, run.finished_at) == (CD, h.clock.now())
    assert h.runs.read(run) == run
    assert h.runs.events(run)[-1] == "cancel"


def test_a_cancel_while_awaiting_approval_clears_the_request(h: Harness) -> None:
    """A cancelled run shows no gate that can no longer be decided."""
    paused = h.in_state(AA)
    assert paused.approval_request is not None
    run = h.cancel.execute(paused.id)
    assert (run.state, run.approval_request) == (CD, None)
    assert h.runs.read(run) == run


@pytest.mark.parametrize("state", [S, F, RJ, CD, C])
def test_cancel_is_refused_once_finished_or_already_cancelling(h: Harness, state: RunState) -> None:
    """A finished run, or one already being cancelled, is left as it is."""
    run = h.in_state(state)
    with pytest.raises(InvalidTransition) as err:
        h.cancel.execute(run.id)
    assert err.value.state is state
    assert h.runs.read(run) == run
    assert h.calls.calls == []


def test_a_cancel_asks_for_admission_after_the_commit(h: Harness) -> None:
    """A cancelled run frees its run slot, so the workflow's queued runs are admitted; the
    call sees the cancel already committed."""
    run = h.cancel.execute(h.in_state(D).id)
    assert (h.calls.calls, h.calls.seen) == (["admit:gated"], [(CD,)])
    assert run.state is CD


def test_cancelling_an_unknown_run_is_refused(h: Harness) -> None:
    """There is no run to cancel."""
    with pytest.raises(RunNotFound):
        h.cancel.execute(new_run_id())


def test_a_failed_admit_after_the_commit_is_logged_and_passed_over(
    h: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """The cancel is committed; the backup job admits the queued runs later."""
    cancel = CancelRun(h.uow_factory, build_transitioner(h.clock), h.clock, broken)
    run = cancel.execute(h.in_state(Q).id)
    assert h.runs.read(run).state is CD
    assert '"admit_after_cancel_failed"' in capsys.readouterr().out
