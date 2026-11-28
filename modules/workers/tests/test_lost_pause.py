"""A worker that dies between its graph pausing and the pause being recorded, end to end.

LangGraph saves the pause in the checkpoint before the child reports it, so a worker killed in
between leaves a run that is still `running` with a paused checkpoint. The dead-worker check
fails the segment and the retry must ask for the approval again, not fail the run.
"""

import sys
from collections.abc import Iterator

import pytest

from apps.platform import Platform
from core.types import JsonObject, RunId, TenantId
from modules.graph.services.checkpointer import open_checkpointer
from modules.retry import DefaultErrorClassifier
from modules.runs import (
    Finished,
    NodeFailed,
    Paused,
    Run,
    RunState,
    SegmentReport,
    StepOutcome,
    SubmitRequest,
)
from modules.workers.services.segment_runner import SegmentRunner
from modules.workers.tests.segments import RecordingNodes
from modules.workflows import discover_workflows
from tests.support.managers.samples.graph import APPROVAL_PAYLOAD
from tests.support.platform import fake_clock

pytestmark = pytest.mark.integration

POOL = "1c0.5m"
# Long enough for any sample's backoff to have passed.
AN_HOUR_S = 3600.0


@pytest.fixture
def runner(platform: Platform, db_url: str) -> Iterator[SegmentRunner]:
    """A segment runner on the platform's database and clock, with the samples imported."""
    discover_workflows("tests.support.managers")
    with open_checkpointer(db_url) as saver:
        yield SegmentRunner(
            platform.uow_factory,
            saver,
            DefaultErrorClassifier(),
            platform.clock,
            frozenset(),
            sys.exit,
            RecordingNodes(),
        )


def submit(platform: Platform, workflow: str) -> RunId:
    """Submit a run of `workflow`; it is admitted and dispatched at once."""
    request = SubmitRequest(workflow, None, TenantId("a"), {"ran": []}, None, None)
    return platform.submit.execute(request).run.id


def segment(platform: Platform, runner: SegmentRunner, run_id: RunId) -> tuple[int, SegmentReport]:
    """Claim the run and run its segment, as a worker and its child would; nothing is recorded."""
    claimed = platform.claim.execute(run_id, "w1", POOL)
    assert claimed is not None
    report = runner.run(run_id, claimed.segment, POOL)
    assert report is not None
    return claimed.segment, report


def recorded(platform: Platform, runner: SegmentRunner, run_id: RunId) -> SegmentReport:
    """Run the next segment and record its outcome, as a worker that stays alive does."""
    number, report = segment(platform, runner, run_id)
    platform.complete.execute(run_id, number, report)
    return report


def worker_dies(platform: Platform, run_id: RunId) -> Run:
    """The worker vanished: the dead-worker check fails the segment, and the retry comes due."""
    clock = fake_clock(platform)
    clock.advance(platform.settings.heartbeat_timeout_s + 1)
    assert platform.reap.execute() == 1
    waiting = read(platform, run_id)
    assert waiting.state is RunState.RETRY_WAIT
    clock.advance(AN_HOUR_S)
    platform.retry_due.execute()
    return waiting


def read(platform: Platform, run_id: RunId) -> Run:
    """The run as it is now."""
    with platform.uow_factory() as uow:
        run = uow.runs.get(run_id)
    assert run is not None
    return run


def failed_nodes(platform: Platform, run_id: RunId) -> list[str]:
    """The nodes the run has a failed step for."""
    with platform.uow_factory() as uow:
        steps = uow.steps.for_run(run_id)
    return [step.node for step in steps if step.outcome is StepOutcome.FAILED]


def paused_at(report: SegmentReport) -> tuple[str, JsonObject]:
    """The node a report paused at, and its payload."""
    assert isinstance(report, Paused)
    return report.node, report.payload


def test_a_pause_the_worker_never_recorded_is_asked_for_again(
    platform: Platform, runner: SegmentRunner
) -> None:
    """The retry reports the pause from the checkpoint; approving it then finishes the run.

    No node failed: `a` finished and the gate paused, so neither is charged an attempt.
    """
    run_id = submit(platform, "gated")
    _, report = segment(platform, runner, run_id)
    assert paused_at(report) == ("gate", APPROVAL_PAYLOAD)
    worker_dies(platform, run_id)
    assert failed_nodes(platform, run_id) == []
    assert paused_at(recorded(platform, runner, run_id)) == ("gate", APPROVAL_PAYLOAD)
    waiting = read(platform, run_id)
    assert waiting.state is RunState.AWAITING_APPROVAL
    assert waiting.approval_request is not None
    assert waiting.approval_request.payload == APPROVAL_PAYLOAD
    platform.decide.execute(run_id, "approve", "ann", None)
    decision: JsonObject = {
        "decision": "approve",
        "decided_by": "ann",
        "comment": None,
        "response": None,
    }
    assert recorded(platform, runner, run_id) == Finished(
        {"ran": ["a", "gate", "c"], "decision": decision}
    )
    done = read(platform, run_id)
    assert (done.state, done.node_attempts, failed_nodes(platform, run_id)) == (
        RunState.SUCCEEDED,
        {},
        [],
    )


def test_a_decision_answers_only_the_gate_it_was_given_for(
    platform: Platform, runner: SegmentRunner
) -> None:
    """g1's approval is not handed to g2 when g2's pause was never recorded."""
    run_id = submit(platform, "gated_twice")
    assert paused_at(recorded(platform, runner, run_id))[0] == "g1"
    platform.decide.execute(run_id, "approve", "ann", None)
    _, report = segment(platform, runner, run_id)
    assert paused_at(report)[0] == "g2"
    worker_dies(platform, run_id)
    assert paused_at(recorded(platform, runner, run_id))[0] == "g2"
    assert read(platform, run_id).state is RunState.AWAITING_APPROVAL


def test_two_pauses_in_one_step_charge_no_node(platform: Platform, runner: SegmentRunner) -> None:
    """The run fails for its graph's shape; `a`, which finished, is not marked as failed."""
    run_id = submit(platform, "two_gates")
    report = recorded(platform, runner, run_id)
    assert isinstance(report, NodeFailed)
    failed = read(platform, run_id)
    assert failed.error is not None
    assert (failed.state, failed.error.type, failed.node_attempts) == (
        RunState.FAILED,
        "multiple_approvals",
        {},
    )
    assert failed_nodes(platform, run_id) == []
