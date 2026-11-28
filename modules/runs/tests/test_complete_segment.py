"""Recording how a segment ended, against a real Postgres with the sample workflows registered."""

from collections.abc import Callable
from datetime import timedelta

import pytest

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.errors import BaseError
from core.statemachine import InvalidTransition
from core.types import new_run_id
from modules.retry import ExponentialBackoff
from modules.runs import (
    ApprovalRequest,
    Cancelled,
    Finished,
    NodeFailed,
    Paused,
    Progress,
    Released,
    Resume,
    Run,
    RunEvent,
    RunFilter,
    RunNotFound,
    RunState,
    RunStep,
    RunUpdate,
    SegmentOutcome,
    StepOutcome,
    Stopped,
)
from modules.runs.runs_module import build_transitioner
from modules.runs.services.complete_segment_service import CompleteSegment
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]

R, RD, RW, AA, C, S, F, CD = (
    RunState.RUNNING,
    RunState.READY,
    RunState.RETRY_WAIT,
    RunState.AWAITING_APPROVAL,
    RunState.CANCELLING,
    RunState.SUCCEEDED,
    RunState.FAILED,
    RunState.CANCELLED,
)
RESULT_MAX_BYTES = 262144
RETRYABLE = BaseError("connection reset", type="ConnectionError")
PERMANENT = BaseError("bad input", type="ValidationError", permanent=True)


class Calls:
    """Stands in for `DispatchRuns` and `AdmitRuns`: records each call and the committed states.

    It reads through its own unit of work, so it sees only what the operation has committed.
    """

    def __init__(self, uow_factory: Factory) -> None:
        """Start with no calls."""
        self._uow_factory = uow_factory
        self.calls: list[str] = []
        self.seen: list[tuple[RunState, ...]] = []

    def dispatch(self) -> None:
        """Record a dispatch."""
        self._record("dispatch")

    def admit(self, workflow_name: str) -> None:
        """Record an admission for the workflow."""
        self._record(f"admit:{workflow_name}")

    def _record(self, call: str) -> None:
        self.calls.append(call)
        with self._uow_factory() as uow:
            self.seen.append(tuple(run.state for run in uow.runs.list(RunFilter(), 10, None)))


class Harness:
    """The operation under test with what a test needs beside it."""

    def __init__(self, uow_factory: Factory, clock: FakeClock) -> None:
        """Register the samples and build `CompleteSegment` with a backoff of exactly its delay."""
        register_samples(uow_factory, clock)
        self.uow_factory = uow_factory
        self.clock = clock
        self.runs = RunStates(uow_factory, build_transitioner(clock), clock)
        self.calls = Calls(uow_factory)
        self.complete = CompleteSegment(
            uow_factory,
            build_transitioner(clock),
            ExponentialBackoff(rand=lambda: 1.0),
            clock,
            RESULT_MAX_BYTES,
            self.calls.dispatch,
            self.calls.admit,
        )

    def record(self, run: Run, outcome: SegmentOutcome) -> Run:
        """Complete the run's current segment with `outcome`; it must be recorded."""
        moved = self.complete.execute(run.id, run.segment, outcome)
        assert moved is not None
        assert self.runs.read(run) == moved
        return moved

    def owned(self, run: Run, update: RunUpdate) -> Run:
        """Write `update` as the segment's own worker would."""
        with self.uow_factory() as uow:
            assert uow.runs.update_owned(run.id, run.segment, update)
            uow.commit()
        return self.runs.read(run)

    def steps(self, run: Run) -> list[RunStep]:
        """The run's step records, oldest first."""
        with self.uow_factory() as uow:
            return list(uow.steps.for_run(run.id))


@pytest.fixture
def h(uow_factory: Factory, clock: FakeClock) -> Harness:
    """The harness on the test's database."""
    return Harness(uow_factory, clock)


def failed_steps(h: Harness, run: Run) -> list[tuple[str, StepOutcome, int]]:
    """The run's steps as (node, outcome, attempt)."""
    return [(s.node, s.outcome, s.attempt) for s in h.steps(run)]


def test_finished_stores_the_result(h: Harness) -> None:
    """The graph's end succeeds the run with its result, then dispatches and admits."""
    run = h.record(h.runs.running(), Finished({"ran": ["a", "b", "c"]}))
    assert (run.state, run.result, run.finished_at, run.error) == (
        S,
        {"ran": ["a", "b", "c"]},
        h.clock.now(),
        None,
    )
    assert h.runs.events(run)[-1] == "succeed"
    assert h.calls.calls == ["dispatch", "admit:linear"]


def test_a_result_over_256_kb_fails_the_run(h: Harness) -> None:
    """A result over the cap fails the run permanently; no node failed, so none is charged."""
    running = h.owned(h.runs.running(), {"node_attempts": {"a": 1}})
    run = h.record(running, Finished({"blob": "x" * RESULT_MAX_BYTES}))
    assert run.error is not None
    assert (run.state, run.result, run.error.type, run.error.permanent) == (
        F,
        None,
        "result_too_large",
        True,
    )
    assert (run.node_attempts, run.finished_at, h.steps(run)) == ({"a": 1}, h.clock.now(), [])
    assert h.runs.events(run)[-1] == "fail"


def test_a_result_at_the_cap_is_stored(h: Harness) -> None:
    """The cap is inclusive: a result of exactly that many bytes of JSON succeeds."""
    padding = RESULT_MAX_BYTES - len('{"blob":""}')
    run = h.record(h.runs.running(), Finished({"blob": "x" * padding}))
    assert run.state is S


# Two bytes each in UTF-8; escaped as JSON's \u00e9 they would be six.
ACCENTED = "\u00e9"
ROOM = RESULT_MAX_BYTES - len('{"blob":""}')


def test_a_non_ascii_result_is_measured_in_utf8_bytes(h: Harness) -> None:
    """A result just under the cap in UTF-8 is stored, though escaped it would be far over."""
    blob = ACCENTED * (ROOM // 2) + "x" * (ROOM % 2)
    run = h.record(h.runs.running(), Finished({"blob": blob}))
    assert (run.state, run.result) == (S, {"blob": blob})


def test_a_non_ascii_result_one_character_over_the_cap_fails(h: Harness) -> None:
    """One more two-byte character takes the result over the cap."""
    blob = ACCENTED * (ROOM // 2 + 1)
    run = h.record(h.runs.running(), Finished({"blob": blob}))
    assert run.error is not None
    assert (run.state, run.error.type) == (F, "result_too_large")


def test_succeeding_clears_an_earlier_error(h: Harness) -> None:
    """A run that failed once and then finished shows no stale failure."""
    waiting = h.record(h.runs.running(), NodeFailed("a", RETRYABLE))
    ready = h.runs.fire(waiting, RunEvent.RETRY_DUE, {"retry_at": None})
    dispatched = h.runs.fire(ready, RunEvent.DISPATCH, {"dispatched_at": h.clock.now()})
    running = h.runs.claimed(dispatched)
    assert running.error == RETRYABLE
    run = h.record(running, Finished({}))
    assert (run.state, run.error) == (S, None)


def test_paused_stores_the_request_and_clears_an_older_decision(h: Harness) -> None:
    """A pause records what to approve and drops the decision of an earlier gate."""
    dispatched = h.runs.dispatched("gated")
    update: RunUpdate = {
        "segment": 1,
        "worker_id": "w1",
        "resume": Resume("i-0", {"decision": "approve"}),
    }
    run = h.runs.fire(dispatched, RunEvent.CLAIM, update)
    paused = h.record(run, Paused("gate", {"question": "carry on?"}, "i-1"))
    request = ApprovalRequest("gate", {"question": "carry on?"}, h.clock.now(), "i-1")
    assert (paused.state, paused.approval_request, paused.resume) == (AA, request, None)
    assert h.steps(run) == []
    assert h.calls.calls == ["dispatch", "admit:gated"]


def test_hand_off_sets_the_pool_and_the_next_nodes_and_dispatches(h: Harness) -> None:
    """A stop before another pool's node makes the run ready on that pool, then dispatches."""
    run = h.record(h.runs.running("two_pools", nodes=("split",)), Stopped(("heavy",)))
    assert (run.state, run.pool, run.segment_nodes) == (RD, "2c2m", ("heavy",))
    assert h.calls.calls == ["dispatch"]


@pytest.mark.parametrize(
    ("workflow", "nodes", "code"),
    [("fan", ("x", "y"), "step_spans_pools"), ("limited", ("a", "slot"), "limited_node_not_alone")],
)
def test_a_step_that_breaks_the_rule_fails_the_run(
    h: Harness, workflow: str, nodes: tuple[str, ...], code: str
) -> None:
    """Next nodes that cannot run as one step fail the run permanently with the rule's code.

    The nodes that ran succeeded, so none is charged an attempt or given a failed step.
    """
    running = h.owned(h.runs.running(workflow), {"node_attempts": {"a": 1}})
    run = h.record(running, Stopped(nodes))
    assert run.error is not None
    assert (run.state, run.error.type, run.error.permanent) == (F, code, True)
    assert (run.node_attempts, run.finished_at, h.steps(run)) == ({"a": 1}, h.clock.now(), [])
    assert h.runs.events(run)[-1] == "fail"


def test_a_retryable_failure_waits_and_counts_the_attempt(h: Harness) -> None:
    """A first failure of a node with attempts left waits out the backoff in `retry_wait`."""
    running = h.runs.at_nodes(h.runs.running("flaky", nodes=("shaky",)), ("shaky",))
    run = h.record(running, NodeFailed("shaky", RETRYABLE))
    assert (run.state, run.node_attempts, run.retry_at, run.error) == (
        RW,
        {"shaky": 1},
        h.clock.now() + timedelta(seconds=1),
        RETRYABLE,
    )
    assert failed_steps(h, run) == [("shaky", StepOutcome.FAILED, 1)]
    (step,) = h.steps(run)
    assert (step.pool, step.worker_id, step.started_at, step.error) == (
        "1c0.5m",
        "w1",
        running.step_started_at,
        RETRYABLE,
    )
    assert h.calls.calls == ["dispatch"]


def test_the_last_attempt_fails_the_run(h: Harness) -> None:
    """The third failure of a node allowed three attempts fails the run."""
    run = h.owned(h.runs.running("flaky", nodes=("shaky",)), {"node_attempts": {"shaky": 2}})
    failed = h.record(run, NodeFailed("shaky", RETRYABLE))
    assert (failed.state, failed.node_attempts, failed.finished_at, failed.retry_at) == (
        F,
        {"shaky": 3},
        h.clock.now(),
        None,
    )
    assert failed_steps(h, run) == [("shaky", StepOutcome.FAILED, 3)]
    assert h.calls.calls == ["dispatch", "admit:flaky"]


def test_a_permanent_failure_fails_at_once(h: Harness) -> None:
    """A permanent error fails the run on its first attempt."""
    run = h.record(h.runs.running("flaky", nodes=("shaky",)), NodeFailed("shaky", PERMANENT))
    assert (run.state, run.error, run.node_attempts) == (F, PERMANENT, {"shaky": 1})


def test_a_failure_with_no_node_is_charged_to_the_nodes_that_were_running(h: Harness) -> None:
    """With no node named, every node running is charged one attempt, from the highest count."""
    running = h.owned(h.runs.running(nodes=("a", "b")), {"node_attempts": {"b": 1}})
    running = h.runs.at_nodes(running, ("a", "b"))
    run = h.record(running, NodeFailed(None, RETRYABLE))
    assert (run.state, run.node_attempts) == (RW, {"a": 2, "b": 2})
    assert failed_steps(h, run) == [("a", StepOutcome.FAILED, 2), ("b", StepOutcome.FAILED, 2)]
    assert {(s.worker_id, s.started_at) for s in h.steps(run)} == {("w1", running.step_started_at)}


def test_a_failure_with_no_node_running_is_charged_to_the_segment(h: Harness) -> None:
    """The nodes the segment started at may have finished, so no node is charged or failed."""
    running = h.owned(h.runs.running(nodes=("a",)), {"node_attempts": {"b": 1}})
    run = h.record(running, NodeFailed(None, RETRYABLE))
    assert (run.state, run.node_attempts, run.segment_attempts, h.steps(run)) == (
        RW,
        {"b": 1},
        1,
        [],
    )
    assert h.runs.events(run)[-1] == "schedule_retry"


def test_the_segments_last_attempt_fails_the_run(h: Harness) -> None:
    """The segment's attempts go by its first node's settings: three, for the samples."""
    running = h.owned(h.runs.running(nodes=("a",)), {"segment_attempts": 2})
    run = h.record(running, NodeFailed(None, RETRYABLE))
    assert (run.state, run.segment_attempts, run.finished_at) == (F, 3, h.clock.now())


@pytest.mark.parametrize(
    ("workflow", "outcome"),
    [
        ("two_pools", Stopped(("heavy",))),
        ("gated", Paused("gate", {"question": "carry on?"}, "i-1")),
    ],
)
def test_a_segment_that_gets_through_clears_its_attempts(
    h: Harness, workflow: str, outcome: SegmentOutcome
) -> None:
    """A hand-off or a pause starts the next segment's count afresh."""
    running = h.owned(h.runs.running(workflow, nodes=("a",)), {"segment_attempts": 2})
    assert h.record(running, outcome).segment_attempts == 0


def test_leaving_running_clears_the_current_nodes_and_progress(h: Harness) -> None:
    """A release hands the run back with no node running, no progress and no worker."""
    running = h.runs.at_nodes(h.runs.running(), ("a",))
    progress = Progress("a", 1, 2, None, h.clock.now())
    running = h.owned(running, {"progress": progress})
    run = h.record(running, Released())
    assert (run.state, run.current_nodes, run.step_started_at, run.progress, run.worker_id) == (
        RD,
        (),
        None,
        None,
        None,
    )
    assert (run.node_attempts, h.steps(run)) == ({}, [])


def test_a_stale_segment_changes_nothing(h: Harness) -> None:
    """A worker presumed dead reports for its old segment: nothing is written or called."""
    old = h.runs.running()
    released = h.runs.fire(old, RunEvent.RELEASE, {"worker_id": None})
    taken = h.runs.claimed(h.runs.fire(released, RunEvent.DISPATCH), "w2")
    history = h.runs.history(old)
    assert h.complete.execute(old.id, old.segment, Finished({})) is None
    assert h.complete.execute(old.id, old.segment, NodeFailed("a", RETRYABLE)) is None
    assert (h.runs.read(old), h.runs.history(old), h.steps(old)) == (taken, history, [])
    assert h.calls.calls == []


def test_finishing_while_cancelling_ends_cancelled_with_no_result(h: Harness) -> None:
    """A cancel that lands while the last node finishes ends the run `cancelled`, once."""
    cancelling = h.runs.fire(h.runs.running(), RunEvent.REQUEST_CANCEL)
    run = h.record(cancelling, Finished({"x": 1}))
    assert (run.state, run.result, run.finished_at) == (CD, None, h.clock.now())
    assert h.runs.events(run)[-1] == "confirm_cancel"
    assert h.complete.execute(run.id, run.segment, Cancelled()) is None
    assert h.runs.events(run).count("confirm_cancel") == 1
    assert h.calls.calls == ["dispatch", "admit:linear"]


def test_a_failure_while_cancelling_stores_nothing_but_the_cancel(h: Harness) -> None:
    """In `cancelling` a failure is not charged: no error, no attempt, no step record."""
    cancelling = h.runs.fire(h.runs.running(), RunEvent.REQUEST_CANCEL)
    run = h.record(cancelling, NodeFailed("a", PERMANENT))
    assert (run.state, run.error, run.node_attempts, h.steps(run)) == (CD, None, {}, [])


def test_a_cancel_reported_for_a_running_run_is_refused(h: Harness) -> None:
    """Only a cancelling run can be confirmed cancelled; the run is left as it was."""
    run = h.runs.running()
    with pytest.raises(InvalidTransition):
        h.complete.execute(run.id, run.segment, Cancelled())
    assert h.runs.read(run) == run


def test_a_second_report_for_a_finished_segment_changes_nothing(h: Harness) -> None:
    """A duplicate report after the run has left `running` is stale."""
    run = h.record(h.runs.running(), Finished({}))
    assert h.complete.execute(run.id, run.segment, Finished({"again": True})) is None
    assert h.runs.read(run) == run


def test_completing_a_run_that_does_not_exist_raises(h: Harness) -> None:
    """The worker only completes a run it claimed, so an unknown ID is an error."""
    with pytest.raises(RunNotFound):
        h.complete.execute(new_run_id(), 1, Finished({}))


def test_a_run_that_leaves_in_progress_asks_for_admission_after_the_commit(h: Harness) -> None:
    """`dispatch` and `admit` run after the commit, so each sees the run already succeeded."""
    h.record(h.runs.running(), Finished({}))
    assert h.calls.calls == ["dispatch", "admit:linear"]
    assert h.calls.seen == [(S,), (S,)]


def test_a_failed_dispatch_or_admit_after_the_commit_is_logged_and_passed_over(
    h: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """The outcome is already committed; the backup job admits and dispatches later."""

    def broken(*_: object) -> None:
        raise RuntimeError("broker down")

    complete = CompleteSegment(
        h.uow_factory,
        build_transitioner(h.clock),
        ExponentialBackoff(rand=lambda: 1.0),
        h.clock,
        RESULT_MAX_BYTES,
        broken,
        broken,
    )
    run = h.runs.running()
    moved = complete.execute(run.id, run.segment, Finished({}))
    assert moved is not None
    assert h.runs.read(run) == moved
    assert moved.state is S
    out = capsys.readouterr().out
    assert '"dispatch_after_complete_failed"' in out
    assert '"admit_after_complete_failed"' in out
