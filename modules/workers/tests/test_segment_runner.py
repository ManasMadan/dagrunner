"""The segment runner against a real Postgres, on the sample workflows, with the run claimed."""

import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import LiteralString

import psycopg
import pytest
from langgraph.pregel.main import Pregel
from psycopg import sql
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import DBAPIError

from core.logging import clear_context, setup_logger
from core.types import JsonObject, RunId
from modules.graph.services.checkpointer import open_checkpointer
from modules.retry import DefaultErrorClassifier
from modules.runs import (
    Finished,
    NodeFailed,
    Paused,
    Progress,
    Resume,
    SegmentReport,
    StepOutcome,
    Stopped,
)
from modules.workers.services.segment_runner import SegmentRunner
from modules.workers.tests.segments import (
    RecordingNodes,
    UowFactory,
    claimed,
    current,
    next_segment,
    register,
    sample_snapshot,
    steps,
    store,
    take_over,
)
from modules.workflows import discover_workflows
from tests.support.fakes import FakeClock
from tests.support.managers.samples.graph import APPROVAL_PAYLOAD

pytestmark = pytest.mark.integration

DECISION: JsonObject = {
    "decision": "approve",
    "decided_by": "ann",
    "comment": None,
    "response": None,
}
START: JsonObject = {"ran": []}
WAIT_TIMEOUT_S = 10.0
LOG_LINE = TypeAdapter(dict[str, object])


@pytest.fixture(autouse=True)
def fresh_log_context() -> Iterator[None]:
    """The runner binds the run to the log context; no test passes it on to the next."""
    clear_context()
    yield
    clear_context()


@pytest.fixture
def nodes() -> RecordingNodes:
    """The runner's node listener."""
    return RecordingNodes()


@pytest.fixture
def runner(
    db_url: str, uow_factory: UowFactory, clock: FakeClock, nodes: RecordingNodes
) -> Iterator[SegmentRunner]:
    """A runner on the test's database, with the sample workflows imported."""
    discover_workflows("tests.support.managers")
    with open_checkpointer(db_url) as saver:
        yield SegmentRunner(
            uow_factory, saver, DefaultErrorClassifier(), clock, frozenset(), sys.exit, nodes
        )


def pause(report: SegmentReport | None) -> Paused:
    """Narrow a report to the pause it must be."""
    assert isinstance(report, Paused)
    return report


def failure(report: SegmentReport | None) -> NodeFailed:
    """Narrow a report to the failure it must be."""
    assert isinstance(report, NodeFailed)
    return report


def test_runs_to_the_end(runner: SegmentRunner, uow_factory: UowFactory) -> None:
    """A graph on one pool with no limits runs to its end in one segment."""
    run = claimed(uow_factory, register(uow_factory, "linear"), START)
    assert runner.run(run.id, 1, "1c0.5m") == Finished({"ran": ["a", "b", "c"]})
    assert [(s.node, s.outcome, s.attempt) for s in steps(uow_factory, run.id)] == [
        ("a", StepOutcome.SUCCEEDED, 1),
        ("b", StepOutcome.SUCCEEDED, 1),
        ("c", StepOutcome.SUCCEEDED, 1),
    ]
    assert {(s.pool, s.worker_id) for s in steps(uow_factory, run.id)} == {("1c0.5m", "worker-1")}
    assert current(uow_factory, run.id).current_nodes == ()


def test_the_node_listener_hears_each_node_start_and_finish(
    runner: SegmentRunner, uow_factory: UowFactory, nodes: RecordingNodes
) -> None:
    """Each node starts and finishes in order, and the segment's end closes the listener."""
    run = claimed(uow_factory, register(uow_factory, "linear"), START)
    runner.run(run.id, 1, "1c0.5m")
    assert nodes.heard == [
        "start a",
        "finish a",
        "start b",
        "finish b",
        "start c",
        "finish c",
        "close",
    ]


def test_the_node_listener_hears_a_node_fail(
    runner: SegmentRunner, uow_factory: UowFactory, nodes: RecordingNodes
) -> None:
    """A node that raises is finished as failed before the segment ends."""
    run = claimed(uow_factory, register(uow_factory, "flaky"), START)
    runner.run(run.id, 1, "1c0.5m")
    assert nodes.heard == ["start a", "finish a", "start shaky", "fail shaky", "close"]


def test_stops_before_a_node_of_another_pool_and_the_other_pool_carries_on(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """The run stops before heavy, a 2c2m worker runs heavy, and 1c0.5m finishes it."""
    run = claimed(uow_factory, register(uow_factory, "two_pools"), START)
    assert runner.run(run.id, 1, "1c0.5m") == Stopped(("heavy",))
    next_segment(uow_factory, run.id, "2c2m", ["heavy"])
    assert runner.run(run.id, 2, "2c2m") == Stopped(("publish",))
    next_segment(uow_factory, run.id, "1c0.5m", ["publish"])
    assert runner.run(run.id, 3, "1c0.5m") == Finished({"ran": ["split", "heavy", "publish"]})


def test_a_limited_node_runs_as_a_segment_of_its_own(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """The run stops before slot, and stops again right after it."""
    run = claimed(uow_factory, register(uow_factory, "limited"), START)
    assert runner.run(run.id, 1, "1c0.5m") == Stopped(("slot",))
    next_segment(uow_factory, run.id, "1c0.5m", ["slot"])
    assert runner.run(run.id, 2, "1c0.5m") == Stopped(("c",))
    assert [s.node for s in steps(uow_factory, run.id)] == ["a", "slot"]


def test_a_pause_reports_its_payload_and_a_resume_passes_the_decision(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """The gate pauses with its payload; the next segment hands it the stored decision."""
    run = claimed(uow_factory, register(uow_factory, "gated"), START)
    paused = pause(runner.run(run.id, 1, "1c0.5m"))
    assert (paused.node, paused.payload) == ("gate", APPROVAL_PAYLOAD)
    resume = Resume(paused.interrupt_id, DECISION)
    next_segment(uow_factory, run.id, "1c0.5m", ["gate"], resume=resume)
    assert runner.run(run.id, 2, "1c0.5m") == Finished(
        {"ran": ["a", "gate", "c"], "decision": DECISION}
    )
    assert [(s.node, s.outcome) for s in steps(uow_factory, run.id)] == [
        ("a", StepOutcome.SUCCEEDED),
        ("gate", StepOutcome.PAUSED),
        ("gate", StepOutcome.SUCCEEDED),
        ("c", StepOutcome.SUCCEEDED),
    ]


def test_a_failing_node_is_reported_with_its_classified_error(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """shaky raises; the report names it and carries the classifier's retryable error."""
    run = claimed(uow_factory, register(uow_factory, "flaky"), START)
    failed = failure(runner.run(run.id, 1, "1c0.5m"))
    assert (failed.node, failed.error.type, failed.error.permanent) == (
        "shaky",
        "RuntimeError",
        False,
    )
    assert failed.error.node == "shaky"
    assert [s.node for s in steps(uow_factory, run.id)] == ["a"]
    assert current(uow_factory, run.id).current_nodes == ("shaky",)


def test_the_next_segment_resumes_at_the_failed_node(
    runner: SegmentRunner, uow_factory: UowFactory, tmp_path: Path
) -> None:
    """After shaky fails once, the next segment starts at shaky; a is not run again."""
    knobs: JsonObject = {"ran": [], "attempts_file": str(tmp_path / "n"), "succeed_on_attempt": 2}
    run = claimed(uow_factory, register(uow_factory, "flaky"), knobs)
    assert isinstance(runner.run(run.id, 1, "1c0.5m"), NodeFailed)
    next_segment(uow_factory, run.id, "1c0.5m", ["shaky"], node_attempts={"shaky": 1})
    report = runner.run(run.id, 2, "1c0.5m")
    assert isinstance(report, Finished)
    assert report.result["ran"] == ["a", "shaky", "c"]
    assert [s.node for s in steps(uow_factory, run.id)] == ["a", "shaky", "c"]


def test_a_node_that_succeeds_clears_its_attempt_count(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A node with failed attempts behind it records the next attempt and clears its count."""
    run = claimed(uow_factory, register(uow_factory, "linear"), START)
    next_segment(uow_factory, run.id, "1c0.5m", ["a"], node_attempts={"a": 2, "c": 1})
    assert isinstance(runner.run(run.id, 2, "1c0.5m"), Finished)
    assert [(s.node, s.attempt) for s in steps(uow_factory, run.id)] == [
        ("a", 3),
        ("b", 1),
        ("c", 2),
    ]
    assert current(uow_factory, run.id).node_attempts == {}


def test_a_missing_version_is_a_retryable_error(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A version this process has no graph for fails retryably: a newer worker may have it."""
    run = claimed(uow_factory, register(uow_factory, "linear", version=2), START)
    failed = failure(runner.run(run.id, 1, "1c0.5m"))
    assert (failed.node, failed.error.type, failed.error.permanent) == (
        None,
        "workflow_version_not_available",
        False,
    )


def test_a_run_pinned_to_a_version_with_no_snapshot_is_the_same_error(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A run whose version was never stored cannot be planned either."""
    run = claimed(uow_factory, replace(sample_snapshot(uow_factory, "linear"), version=3), START)
    assert failure(runner.run(run.id, 1, "1c0.5m")).error.type == "workflow_version_not_available"


def test_a_builder_that_returns_no_graph_fails(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """The broken sample registered a builder that returns None before its module failed."""
    snapshot = store(uow_factory, replace(sample_snapshot(uow_factory, "linear"), name="broken"))
    run = claimed(uow_factory, snapshot, START)
    failed = failure(runner.run(run.id, 1, "1c0.5m"))
    assert (failed.node, failed.error.type) == (None, "not_a_graph")


def test_two_pauses_in_one_step_fail_permanently(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """One decision cannot answer two gates, so the run cannot go on."""
    run = claimed(uow_factory, register(uow_factory, "two_gates"), START)
    failed = failure(runner.run(run.id, 1, "1c0.5m"))
    assert (failed.node, failed.error.type, failed.error.permanent) == (
        None,
        "multiple_approvals",
        True,
    )
    assert "g1, g2" in failed.error.message


def test_a_result_that_is_not_json_fails_permanently(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A NaN in the final state cannot be stored as JSON, so it is not stored as null either."""
    run = claimed(uow_factory, register(uow_factory, "unstorable"), START)
    failed = failure(runner.run(run.id, 1, "1c0.5m"))
    assert (failed.node, failed.error.type, failed.error.permanent) == (
        None,
        "result_not_json",
        True,
    )


def test_progress_reaches_the_run_row(
    runner: SegmentRunner, uow_factory: UowFactory, clock: FakeClock
) -> None:
    """A node's progress report is written to the run while the segment owns it."""
    run = claimed(uow_factory, register(uow_factory, "progressing"), START)
    assert runner.run(run.id, 1, "1c0.5m") == Finished({"ran": ["count"]})
    assert current(uow_factory, run.id).progress == Progress("count", 1, 2, "half", clock.now())


def test_a_child_that_lost_the_run_stops_and_writes_nothing_more(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """Another worker claimed segment 2, so segment 1 does not start."""
    run = claimed(uow_factory, register(uow_factory, "linear"), START)
    take_over(uow_factory, run.id)
    assert runner.run(run.id, 1, "1c0.5m") is None
    assert steps(uow_factory, run.id) == []


def test_a_run_lost_mid_segment_stops_at_the_next_write(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A takeover while wait runs: wait's finish changes nothing and the segment gives up."""
    run = claimed(uow_factory, register(uow_factory, "slow"), {"ran": [], "wait_s": 1.0})
    reports = run_in_background(runner, run.id)
    wait_for_node(uow_factory, run.id, "wait")
    take_over(uow_factory, run.id)
    assert reports() == [None]
    assert [s.node for s in steps(uow_factory, run.id)] == ["a"]
    assert current(uow_factory, run.id).current_nodes == ("wait",)


def test_a_task_inside_a_node_is_not_taken_for_a_node(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """The task's own start and finish events write nothing; only the node is recorded."""
    run = claimed(uow_factory, register(uow_factory, "tasked"), START)
    assert runner.run(run.id, 1, "1c0.5m") == Finished({"ran": ["work"]})
    assert [s.node for s in steps(uow_factory, run.id)] == ["work"]


def test_progress_from_a_lost_run_changes_nothing(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A takeover while count waits: its progress report is not written, and the segment stops."""
    run = claimed(uow_factory, register(uow_factory, "progressing"), {"ran": [], "wait_s": 1.0})
    reports = run_in_background(runner, run.id)
    wait_for_node(uow_factory, run.id, "count")
    take_over(uow_factory, run.id)
    assert reports() == [None]
    assert current(uow_factory, run.id).progress is None
    assert steps(uow_factory, run.id) == []


def run_in_background(
    runner: SegmentRunner, run_id: RunId
) -> Callable[[], list[SegmentReport | None]]:
    """Start segment 1 on a thread; the returned call waits for it and gives its report."""
    reports: list[SegmentReport | None] = []
    thread = threading.Thread(target=lambda: reports.append(runner.run(run_id, 1, "1c0.5m")))
    thread.start()

    def join() -> list[SegmentReport | None]:
        thread.join(timeout=WAIT_TIMEOUT_S)
        return reports

    return join


def wait_for_node(uow_factory: UowFactory, run_id: RunId, node: str) -> None:
    """Wait until the run row shows `node` running."""
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    while current(uow_factory, run_id).current_nodes != (node,):
        assert time.monotonic() < deadline, f"{node} never started"
        time.sleep(0.02)


def test_a_node_that_pauses_keeps_its_attempt_count(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A gate that pauses has not got past what failed before; it runs again on resume."""
    run = claimed(uow_factory, register(uow_factory, "gated"), START)
    next_segment(uow_factory, run.id, "1c0.5m", ["a"], node_attempts={"gate": 1})
    assert pause(runner.run(run.id, 2, "1c0.5m")).node == "gate"
    assert [(s.node, s.attempt) for s in steps(uow_factory, run.id)] == [("a", 1), ("gate", 2)]
    assert current(uow_factory, run.id).node_attempts == {"gate": 1}


def test_a_line_logged_inside_a_node_names_the_node_and_its_attempt(
    runner: SegmentRunner, uow_factory: UowFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    """The node's own logger needs no context of its own; after the node, nothing names it."""
    run = claimed(uow_factory, register(uow_factory, "chatty"), START)
    next_segment(uow_factory, run.id, "1c0.5m", ["talk"], node_attempts={"talk": 1})
    capsys.readouterr()
    assert runner.run(run.id, 2, "1c0.5m") == Finished({"ran": ["talk", "a"]})
    setup_logger("test").info("after_the_segment")
    lines = [LOG_LINE.validate_json(line) for line in capsys.readouterr().out.splitlines()]
    inside = next(line for line in lines if line["event"] == "inside_node")
    assert (inside["node"], inside["attempt"], inside["workflow"]) == ("talk", 2, "chatty")
    after = lines[-1]
    assert after["event"] == "after_the_segment"
    assert "node" not in after
    assert "attempt" not in after


def test_a_failing_step_write_is_raised_not_reported(
    runner: SegmentRunner, uow_factory: UowFactory, db_url: str
) -> None:
    """The platform's own write failing is not the node's failure: the child ends unreported."""
    run = claimed(uow_factory, register(uow_factory, "linear"), START)
    refuse(db_url, "BEFORE INSERT ON run_steps")
    with pytest.raises(DBAPIError, match="refused by the test"):
        runner.run(run.id, 1, "1c0.5m")


def test_a_failing_progress_write_is_raised_not_reported(
    runner: SegmentRunner, uow_factory: UowFactory, db_url: str
) -> None:
    """The progress write fails inside the node, but it is raised as the platform's failure."""
    run = claimed(uow_factory, register(uow_factory, "progressing"), START)
    refuse(
        db_url,
        "BEFORE UPDATE OF progress ON runs FOR EACH ROW"
        " WHEN (jsonb_typeof(NEW.progress) = 'object')",
    )
    with pytest.raises(DBAPIError, match="refused by the test"):
        runner.run(run.id, 1, "1c0.5m")


def test_an_event_that_does_not_parse_is_raised_not_reported(
    runner: SegmentRunner, uow_factory: UowFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stream event the runner cannot read is its own failure, not the graph's."""
    run = claimed(uow_factory, register(uow_factory, "linear"), START)

    def odd_stream(*_args: object, **_kwargs: object) -> Iterator[object]:
        yield {"no_name": True}

    monkeypatch.setattr(Pregel, "stream", odd_stream)
    with pytest.raises(ValidationError, match="name"):
        runner.run(run.id, 1, "1c0.5m")


def test_a_failure_while_tracking_a_node_is_raised_not_reported(
    db_url: str, uow_factory: UowFactory
) -> None:
    """The clock breaking at a node's start is the runner's failure, not the node's."""
    run = claimed(uow_factory, register(uow_factory, "linear"), START)
    with open_checkpointer(db_url) as saver:
        broken = SegmentRunner(
            uow_factory,
            saver,
            DefaultErrorClassifier(),
            BrokenClock(),
            frozenset(),
            sys.exit,
            RecordingNodes(),
        )
        with pytest.raises(ClockStopped):
            broken.run(run.id, 1, "1c0.5m")
    assert steps(uow_factory, run.id) == []


class ClockStopped(Exception):
    """What `BrokenClock` raises."""


class BrokenClock:
    """A clock that cannot tell the time."""

    def now(self) -> datetime:
        """Fail."""
        raise ClockStopped


def refuse(db_url: str, when: LiteralString) -> None:
    """Make Postgres refuse a write: a trigger that raises, fired `when`."""
    with psycopg.connect(db_url, autocommit=True) as connection:
        connection.execute(
            "CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'refused by the test'; END $$"
        )
        trigger = sql.SQL("CREATE TRIGGER refuse {} EXECUTE FUNCTION refuse()")
        connection.execute(trigger.format(sql.SQL(when)))


def test_each_instance_of_a_fanned_out_node_is_recorded_from_its_own_start(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """`Send` runs piece three times in one step; each run gets a step with its start time."""
    knobs: JsonObject = {"ran": [], "items": ["x", "y", "z"]}
    run = claimed(uow_factory, register(uow_factory, "fanned"), knobs)
    assert isinstance(runner.run(run.id, 1, "1c0.5m"), Finished)
    pieces = [s for s in steps(uow_factory, run.id) if s.node == "piece"]
    assert [(s.attempt, s.started_at is not None) for s in pieces] == [(1, True)] * 3


def test_a_fanned_out_instance_that_fails_is_charged_to_its_node_and_keeps_its_count(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """A sibling that succeeded first neither hides the failed run of piece nor clears its count.

    Clearing it would let the failing instance retry forever, starting from attempt one.
    """
    knobs: JsonObject = {"ran": [], "items": ["x", "bad"]}
    run = claimed(uow_factory, register(uow_factory, "fanned"), knobs)
    next_segment(uow_factory, run.id, "1c0.5m", ["a"], node_attempts={"piece": 1})
    failed = failure(runner.run(run.id, 2, "1c0.5m"))
    assert (failed.node, failed.error.type) == ("piece", "RuntimeError")
    after = current(uow_factory, run.id)
    assert (after.current_nodes, after.node_attempts) == (("piece",), {"piece": 1})


def test_a_stop_before_a_fan_out_names_the_node_once(
    runner: SegmentRunner, uow_factory: UowFactory
) -> None:
    """LangGraph lists piece once per `Send`; the next step is one node all the same."""
    knobs: JsonObject = {"ran": [], "items": ["x", "y"]}
    run = claimed(uow_factory, register(uow_factory, "fanned_pools"), knobs)
    assert runner.run(run.id, 1, "1c0.5m") == Stopped(("piece",))
