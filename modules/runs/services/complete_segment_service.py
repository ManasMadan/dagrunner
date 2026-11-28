"""The complete operation: record how a segment ended, as one event on the run."""

import json
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from core.clock import Clock
from core.errors import BaseError
from core.logging import setup_logger
from core.types import JsonObject, RunId
from modules.retry import RetryPolicy
from modules.runs.dto.approval_request_dto import ApprovalRequest
from modules.runs.dto.finished_dto import Finished
from modules.runs.dto.node_failed_dto import NodeFailed
from modules.runs.dto.paused_dto import Paused
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_step_dto import RunStep
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.dto.segment_outcome_dto import SegmentOutcome
from modules.runs.dto.stopped_dto import Stopped
from modules.runs.enums.run_state import IN_PROGRESS_STATES, RunState
from modules.runs.enums.step_outcome import StepOutcome
from modules.runs.errors.result_too_large_error import ResultTooLarge
from modules.runs.errors.run_not_found_error import RunNotFound
from modules.runs.protocols.runs_unit_of_work_protocol import (
    RunsUnitOfWork,
    RunsUnitOfWorkFactory,
)
from modules.runs.services.event_for import event_for
from modules.runs.services.pinned_snapshot import pinned_snapshot
from modules.runs.services.transitioner import Transitioner
from modules.workflows import StepRuleViolation, WorkflowSnapshot, pool_for_step

logger = setup_logger(__name__)

# Every event out of a segment leaves no node running, so nothing about one is kept.
NO_NODE_RUNNING: RunUpdate = {"current_nodes": (), "step_started_at": None, "progress": None}


class CompleteSegment:
    """Fires the event that records a segment's outcome (spec sections 9 and 11).

    Every write is guarded on the segment number, so a worker presumed dead that reports late
    changes nothing. Afterwards the run may be ready again, so it asks for a dispatch, and when
    the run left "in progress" it frees a run slot, so it asks for the workflow's queued runs to
    be admitted.
    """

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        transitioner: Transitioner,
        retry_policy: RetryPolicy,
        clock: Clock,
        result_max_bytes: int,
        dispatch: Callable[..., object],
        admit: Callable[..., object],
    ) -> None:
        """Keep the collaborators, the result cap, and the dispatch and admit calls."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._retry_policy = retry_policy
        self._clock = clock
        self._result_max_bytes = result_max_bytes
        self._dispatch = dispatch
        self._admit = admit

    def execute(self, run_id: RunId, segment: int, outcome: SegmentOutcome) -> Run | None:
        """Record `outcome` for `segment` of the run.

        Returns None when the segment is stale: the run is in a later segment, or has already
        left `running` and `cancelling`. Raises `RunNotFound` for an unknown run, since a
        worker only completes a run it claimed.
        """
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id, for_update=True)
            if run is None:
                raise RunNotFound(run_id)
            if run.segment != segment or run.state not in {RunState.RUNNING, RunState.CANCELLING}:
                return None
            moved = self._record(uow, run, outcome)
            uow.commit()
        # The outcome is committed. A failure from here on loses only a wake-up, which the
        # scheduler's backup admit-and-dispatch job makes good (spec section 15), so it is
        # logged and passed over rather than failing a completion that already happened.
        try:
            self._dispatch()
        except Exception:
            logger.exception("dispatch_after_complete_failed", run_id=str(run_id))
        # The row is locked and its state and segment checked, so the event goes through.
        if moved is not None and moved.state not in IN_PROGRESS_STATES:
            try:
                self._admit(moved.workflow_name)
            except Exception:
                logger.exception("admit_after_complete_failed", run_id=str(run_id))
        return moved

    def _record(self, uow: RunsUnitOfWork, run: Run, outcome: SegmentOutcome) -> Run | None:
        """Fire the event for `outcome`, with what it stores."""
        now = self._clock.now()
        if run.state is RunState.CANCELLING:
            # The run was cancelled: whatever the segment did is dropped, nothing is charged.
            return self._fire(uow, run, outcome, {"finished_at": now})
        too_large = self._too_large(outcome)
        if too_large is not None:
            return self._fail_run(uow, run, too_large, now)
        match outcome:
            case NodeFailed():
                return self._failed(uow, run, outcome, now)
            case Stopped():
                return self._handed_off(uow, run, outcome, now)
            case Finished(result=result):
                # A run that failed a node before carries that error; a success clears it.
                update: RunUpdate = {"result": result, "error": None, "finished_at": now}
                return self._fire(uow, run, outcome, update)
            case Paused(node=node, payload=payload, interrupt_id=interrupt_id):
                request = ApprovalRequest(node, payload, now, interrupt_id)
                asked: RunUpdate = {
                    "approval_request": request,
                    "resume": None,
                    "segment_attempts": 0,
                }
                return self._fire(uow, run, outcome, asked)
            case _:
                # A release hands the run back. A cancel for a run that is not cancelling is
                # refused by the run machine.
                return self._fire(uow, run, outcome, {"worker_id": None})

    def _too_large(self, outcome: SegmentOutcome) -> ResultTooLarge | None:
        """The error for a finished result over the cap, measured as UTF-8 bytes of JSON."""
        if not isinstance(outcome, Finished):
            return None
        text = json.dumps(outcome.result, ensure_ascii=False, separators=(",", ":"))
        size_bytes = len(text.encode())
        if size_bytes <= self._result_max_bytes:
            return None
        return ResultTooLarge(size_bytes, self._result_max_bytes)

    def _fail_run(
        self, uow: RunsUnitOfWork, run: Run, error: BaseError, now: datetime
    ) -> Run | None:
        """Fail the run for something the platform found, not a node: no node is charged.

        The nodes that ran all succeeded, so they get no failed step and no attempt.
        """
        failure = NodeFailed(None, error)
        update: RunUpdate = {"error": error, "finished_at": now}
        return self._fire(uow, run, failure, update, detail={"error": error.type})

    def _handed_off(
        self, uow: RunsUnitOfWork, run: Run, outcome: Stopped, now: datetime
    ) -> Run | None:
        """Make the run ready on the pool of its next nodes, or fail it if they break the rule."""
        try:
            pool = pool_for_step(pinned_snapshot(uow, run), outcome.next_nodes)
        except StepRuleViolation as violation:
            # The class leaves it retryable, but the graph's shape will not change on a retry.
            error = BaseError(violation.detail, type=violation.code, permanent=True)
            return self._fail_run(uow, run, error, now)
        update: RunUpdate = {
            "pool": pool,
            "segment_nodes": outcome.next_nodes,
            "segment_attempts": 0,
        }
        return self._fire(uow, run, outcome, update)

    def _failed(
        self, uow: RunsUnitOfWork, run: Run, outcome: NodeFailed, now: datetime
    ) -> Run | None:
        """Charge an attempt to the failed nodes, or to the segment, and retry or fail.

        Each charged node gets a failed step. With no node to charge, the attempt is the
        segment's: no node failed, so none gets a step, but the attempt still counts, or a
        segment that keeps dying between nodes would retry forever (spec section 6, point 14).
        """
        snapshot = pinned_snapshot(uow, run)
        charged = charged_nodes(run, outcome)
        update: RunUpdate = {"error": outcome.error}
        if charged:
            attempt = 1 + max(run.node_attempts.get(node, 0) for node in charged)
            update["node_attempts"] = {**run.node_attempts, **dict.fromkeys(charged, attempt)}
            for node in charged:
                uow.steps.append(failed_step(run, snapshot, node, attempt, outcome.error, now))
        else:
            attempt = run.segment_attempts + 1
            update["segment_attempts"] = attempt
        # Nodes in one step share a pool but not their retry settings; I take the first charged
        # node's on purpose, so one failure gets one decision rather than one per node. The
        # segment's attempts go by the settings of the first node it started at.
        retry = snapshot.nodes[(charged or run.segment_nodes)[0]].retry
        decision = self._retry_policy.decide(retry, attempt, outcome.error)
        if decision.retry:
            update["retry_at"] = now + timedelta(seconds=decision.delay_s)
        else:
            update["finished_at"] = now
        detail: JsonObject = {
            "nodes": list(charged),
            "attempt": attempt,
            "error": outcome.error.type,
        }
        return self._fire(uow, run, outcome, update, decision.retry, detail)

    def _fire(
        self,
        uow: RunsUnitOfWork,
        run: Run,
        outcome: SegmentOutcome,
        update: RunUpdate,
        will_retry: bool = False,
        detail: JsonObject | None = None,
    ) -> Run | None:
        """Fire the outcome's event in the run's segment, leaving no node running."""
        event = event_for(run.state, outcome, will_retry)
        return self._transitioner.fire(
            uow,
            run,
            event,
            {**update, **NO_NODE_RUNNING},
            detail={"segment": run.segment, **(detail or {})},
            segment=run.segment,
        )


def charged_nodes(run: Run, outcome: NodeFailed) -> tuple[str, ...]:
    """The nodes a failure costs an attempt: the one named, else those running, else none.

    With no node running, the segment failed before its first node began, between two nodes,
    or after its last. The nodes the segment started at may have finished already, so they
    are not charged; the caller charges the segment instead.
    """
    if outcome.node is not None:
        return (outcome.node,)
    return run.current_nodes


def failed_step(
    run: Run, snapshot: WorkflowSnapshot, node: str, attempt: int, error: BaseError, now: datetime
) -> RunStep:
    """The record of `node` failing. A node that never reported a start has no worker or start."""
    started = node in run.current_nodes
    return RunStep(
        id=uuid.uuid7(),
        run_id=run.id,
        node=node,
        attempt=attempt,
        outcome=StepOutcome.FAILED,
        error=error,
        pool=snapshot.nodes[node].runs_on,
        worker_id=run.worker_id if started else None,
        started_at=run.step_started_at if started else None,
        finished_at=now,
    )
