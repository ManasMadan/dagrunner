"""Deciding a run's approval gate, against a real Postgres with the sample workflows registered."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

import pytest
from sqlalchemy import column, func, select, table

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.statemachine import InvalidTransition
from core.types import new_run_id
from modules.runs import (
    AwaitingWithoutRequest,
    Resume,
    Run,
    RunEvent,
    RunNotFound,
    RunState,
    RunsUnitOfWork,
    StateChange,
)
from modules.runs.runs_module import build_transitioner
from modules.runs.services.decide_approval_service import DecideApproval
from tests.support.after_commit import AfterCommitCalls, broken
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]


class Heard:
    """A state change listener that keeps every change it is told of."""

    def __init__(self) -> None:
        """Start having heard nothing."""
        self.changes: list[StateChange] = []

    def on_change(self, uow: RunsUnitOfWork, change: StateChange) -> None:
        """Keep the change."""
        del uow
        self.changes.append(change)


def lock_waiters(uow_factory: Factory) -> int:
    """Count the backends of this database waiting on a lock, read in a fresh transaction."""
    activity = table("pg_stat_activity", column("datname"), column("wait_event_type"))
    query = (
        select(func.count())
        .select_from(activity)
        .where(activity.c.datname == func.current_database())
        .where(activity.c.wait_event_type == "Lock")
    )
    with uow_factory() as uow:
        return uow.session.execute(query).scalar_one()


def two_wait(uow_factory: Factory) -> bool:
    """Say, after a short pause, whether two backends are waiting on a lock."""
    time.sleep(0.01)
    return lock_waiters(uow_factory) == 2


class Harness:
    """`DecideApproval` with what a test needs beside it."""

    def __init__(self, uow_factory: Factory, clock: FakeClock) -> None:
        """Register the samples and build the operation with a recording dispatch."""
        register_samples(uow_factory, clock)
        self.uow_factory = uow_factory
        self.clock = clock
        self.runs = RunStates(uow_factory, build_transitioner(clock), clock)
        self.calls = AfterCommitCalls(uow_factory)
        self.decide = DecideApproval(
            uow_factory, build_transitioner(clock), clock, self.calls.dispatch
        )

    def approvals(self, run: Run) -> list[tuple[str, str, str, str | None]]:
        """The run's approval records as (node, decision, decided_by, comment)."""
        with self.uow_factory() as uow:
            return [
                (a.node, a.decision, a.decided_by, a.comment) for a in uow.approvals.for_run(run.id)
            ]


@pytest.fixture
def h(uow_factory: Factory, clock: FakeClock) -> Harness:
    """The harness on the test's database."""
    return Harness(uow_factory, clock)


def test_approve_stores_the_decision_writes_the_record_and_dispatches(h: Harness) -> None:
    """An approve makes the run ready with the decision to resume with, records the gate with
    the request it answered, and asks for a dispatch once that is committed."""
    paused = h.runs.paused({"draft": "hi"})
    h.clock.advance(30)
    run = h.decide.execute(paused.id, "approve", "ana", "looks right", {"reply": "edited"})
    assert (run.state, run.approval_request) == (RunState.READY, None)
    # The decision names the pause it answers, so it can resume only that one.
    assert run.resume == Resume(
        "i-1",
        {
            "decision": "approve",
            "decided_by": "ana",
            "comment": "looks right",
            "response": {"reply": "edited"},
        },
    )
    assert h.runs.read(run) == run
    with h.uow_factory() as uow:
        [record] = uow.approvals.for_run(run.id)
    assert (
        record.node,
        record.payload,
        record.decision,
        record.decided_by,
        record.comment,
        record.response,
    ) == ("gate", {"draft": "hi"}, "approve", "ana", "looks right", {"reply": "edited"})
    assert paused.approval_request is not None
    assert (record.requested_at, record.decided_at) == (
        paused.approval_request.requested_at,
        h.clock.now(),
    )
    assert h.runs.events(run)[-1] == "approve"
    assert (h.calls.calls, h.calls.seen) == (["dispatch"], [(RunState.READY,)])


def test_reject_ends_the_run_and_nothing_is_dispatched(h: Harness) -> None:
    """A reject finishes the run without resuming the graph: no resume, no dispatch. A response
    sent with it has nothing to answer, so it is not kept."""
    paused = h.runs.paused()
    run = h.decide.execute(paused.id, "reject", "bo", None, {"reply": "unused"})
    assert (run.state, run.approval_request, run.resume, run.finished_at) == (
        RunState.REJECTED,
        None,
        None,
        h.clock.now(),
    )
    assert h.approvals(run) == [("gate", "reject", "bo", None)]
    with h.uow_factory() as uow:
        assert [a.response for a in uow.approvals.for_run(run.id)] == [None]
    assert h.runs.events(run)[-1] == "reject"
    assert h.calls.calls == []


def test_a_second_decision_is_refused(h: Harness) -> None:
    """A rejected run permits nothing, so a second decision names no permitted event."""
    decided = h.decide.execute(h.runs.paused().id, "reject", "ana", None)
    with pytest.raises(InvalidTransition) as err:
        h.decide.execute(decided.id, "approve", "bo", None)
    assert (err.value.state, err.value.permitted) == (RunState.REJECTED, frozenset())
    assert h.approvals(decided) == [("gate", "reject", "ana", None)]


def test_an_approve_after_an_approve_is_refused(h: Harness) -> None:
    """An approved run is ready; deciding again is refused and records nothing more."""
    decided = h.decide.execute(h.runs.paused().id, "approve", "ana", None)
    with pytest.raises(InvalidTransition):
        h.decide.execute(decided.id, "approve", "ana", None)
    assert len(h.approvals(decided)) == 1
    assert h.runs.read(decided) == decided


def test_an_approve_and_a_reject_together_record_exactly_one(h: Harness) -> None:
    """Two decisions at the same moment: one is recorded, the other meets the new state.

    The test holds the run's row lock itself until both decisions are waiting on it, so they
    certainly overlap. Without the operation's own lock both would read `awaiting_approval`
    and the loser's guarded update would change no row.
    """
    paused = h.runs.paused()

    def decide(decision: Literal["approve", "reject"]) -> Run | InvalidTransition:
        try:
            return h.decide.execute(paused.id, decision, decision, None)
        except InvalidTransition as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        with h.uow_factory() as holder:
            assert holder.runs.get(paused.id, for_update=True) is not None
            futures = [pool.submit(decide, d) for d in ("approve", "reject")]
            assert any(two_wait(h.uow_factory) for _ in range(1000))
        results = [future.result() for future in futures]
    assert sorted(type(r).__name__ for r in results) == ["InvalidTransition", "Run"]
    [won] = [r for r in results if isinstance(r, Run)]
    winner = "approve" if won.state is RunState.READY else "reject"
    assert h.approvals(paused) == [("gate", winner, winner, None)]
    assert h.runs.read(paused) == won
    assert [e for e in h.runs.events(paused) if e in {"approve", "reject"}] == [winner]


@pytest.mark.parametrize("event", [None, RunEvent.SUCCEED])
def test_a_decision_on_a_run_that_is_not_waiting_is_refused(
    h: Harness, event: RunEvent | None
) -> None:
    """A running or finished run has no gate to decide; nothing is recorded."""
    running = h.runs.running("gated")
    run = running if event is None else h.runs.fire(running, event)
    with pytest.raises(InvalidTransition):
        h.decide.execute(run.id, "approve", "ana", None)
    assert h.runs.read(run) == run
    assert (h.approvals(run), h.calls.calls) == ([], [])


def test_a_decision_on_an_unknown_run_is_refused(h: Harness) -> None:
    """There is no run to decide."""
    with pytest.raises(RunNotFound):
        h.decide.execute(new_run_id(), "approve", "ana", None)


def test_a_run_awaiting_approval_without_a_request_is_refused(h: Harness) -> None:
    """Every pause stores its request, so one without it is a bug. It is caught before any
    event is fired, so no listener hears of a change that is then rolled back."""
    run = h.runs.fire(h.runs.running("gated"), RunEvent.PAUSE_FOR_APPROVAL)
    heard = Heard()
    transitioner = build_transitioner(h.clock, [heard])
    decide = DecideApproval(h.uow_factory, transitioner, h.clock, h.calls.dispatch)
    with pytest.raises(AwaitingWithoutRequest):
        decide.execute(run.id, "approve", "ana", None)
    assert h.runs.read(run) == run
    assert (h.approvals(run), h.calls.calls, heard.changes) == ([], [], [])


def test_a_failed_dispatch_after_the_commit_is_logged_and_passed_over(
    h: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """The approval is committed; the backup job dispatches the run later."""
    decide = DecideApproval(h.uow_factory, build_transitioner(h.clock), h.clock, broken)
    run = decide.execute(h.runs.paused().id, "approve", "ana", None)
    assert h.runs.read(run).state is RunState.READY
    assert '"dispatch_after_decision_failed"' in capsys.readouterr().out
