"""The decide operation: a human approves or rejects the gate a run is waiting at."""

import uuid
from collections.abc import Callable
from typing import Literal

from core.clock import Clock
from core.logging import setup_logger
from core.types import JsonObject, RunId
from modules.runs.dto.approval_record_dto import ApprovalRecord
from modules.runs.dto.resume_dto import Resume
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.enums.run_event import RunEvent
from modules.runs.errors.awaiting_without_request_error import AwaitingWithoutRequest
from modules.runs.errors.run_not_found_error import RunNotFound
from modules.runs.machines.run_machine import RUN_MACHINE
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWorkFactory
from modules.runs.services.fired_under_lock import fired_under_lock
from modules.runs.services.transitioner import Transitioner

logger = setup_logger(__name__)


class DecideApproval:
    """Fires `approve` or `reject` on a run waiting for approval (spec sections 9 and 11).

    The run is read `FOR UPDATE`, so of two decisions at once the second waits for the first
    to commit, meets the new state, and the run machine refuses it: exactly one is recorded.
    An approve stores the decision as `resume` for the next segment to hand the graph; a reject
    ends the run and the graph is never resumed (spec section 6, point 5).
    """

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        transitioner: Transitioner,
        clock: Clock,
        dispatch: Callable[..., object],
    ) -> None:
        """Keep the collaborators and the dispatch call (`DispatchRuns`)."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._clock = clock
        self._dispatch = dispatch

    def execute(
        self,
        run_id: RunId,
        decision: Literal["approve", "reject"],
        decided_by: str,
        comment: str | None,
        response: JsonObject | None = None,
    ) -> Run:
        """Record the decision and return the run as it now is.

        An approve hands `response` to the paused node with the decision; a reject drops it.

        Raises `RunNotFound` for an unknown run and `InvalidTransition` when the run is not
        awaiting approval, which includes a second decision.
        """
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id, for_update=True)
            if run is None:
                raise RunNotFound(run_id)
            now = self._clock.now()
            event = RunEvent.APPROVE if decision == "approve" else RunEvent.REJECT
            # Both checks come before the event is fired, so no listener hears of a change that
            # is then rolled back. The machine's refusal comes first: a run that is not waiting
            # is told so, whatever its request.
            RUN_MACHINE.target(event, run.state)
            request = run.approval_request
            if request is None:
                raise AwaitingWithoutRequest(run_id)
            update: RunUpdate = {"approval_request": None}
            if event is RunEvent.APPROVE:
                # Tied to the pause it answers, so it can never resume a later gate.
                update["resume"] = Resume(
                    request.interrupt_id,
                    {
                        "decision": decision,
                        "decided_by": decided_by,
                        "comment": comment,
                        "response": response,
                    },
                )
            else:
                update["finished_at"] = now
                response = None
            decided = fired_under_lock(
                self._transitioner.fire(uow, run, event, update, detail={"decided_by": decided_by}),
                run_id,
            )
            uow.approvals.append(
                ApprovalRecord(
                    id=uuid.uuid7(),
                    run_id=run.id,
                    node=request.node,
                    payload=request.payload,
                    decision=decision,
                    decided_by=decided_by,
                    comment=comment,
                    response=response,
                    requested_at=request.requested_at,
                    decided_at=now,
                )
            )
            uow.commit()
        if event is RunEvent.APPROVE:
            # The decision is committed. A lost dispatch is made good by the scheduler's
            # backup job (spec section 15), so a failure here is logged and passed over.
            try:
                self._dispatch()
            except Exception:
                logger.exception("dispatch_after_decision_failed", run_id=str(run_id))
        return decided
