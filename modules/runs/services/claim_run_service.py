"""The claim operation: a worker takes a dispatched run for its next segment."""

from core.clock import Clock
from core.types import JsonObject, RunId
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState
from modules.runs.errors.dispatched_without_time_error import DispatchedWithoutTime
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWorkFactory
from modules.runs.services.transitioner import Transitioner


class ClaimRun:
    """Fires `claim` for the worker that received a run's message (spec section 11).

    The segment number rises by one, so every later write from this worker is guarded on it and
    a worker presumed dead can no longer change the run.
    """

    def __init__(
        self, uow_factory: RunsUnitOfWorkFactory, transitioner: Transitioner, clock: Clock
    ) -> None:
        """Keep the transaction source, the transitioner and the clock."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._clock = clock

    def execute(self, run_id: RunId, worker_id: str, pool: str) -> Run | None:
        """Claim the run for `worker_id` on `pool`, or return None when the message is stale.

        A message is stale when its run is not `dispatched` (a duplicate, a cancelled run, a
        run another worker holds) or is dispatched to another pool: a late copy left on the
        queue of a pool the run has since left must not run its nodes in the wrong place. A
        message naming no run is stale too; there is nothing to claim. The caller acks a stale
        message and drops it.
        """
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id, for_update=True)
            if run is None or run.state is not RunState.DISPATCHED or run.pool != pool:
                return None
            now = self._clock.now()
            update: RunUpdate = {
                "segment": run.segment + 1,
                "worker_id": worker_id,
                "heartbeat_at": now,
            }
            if run.started_at is None:
                update["started_at"] = now
            if run.dispatched_at is None:
                raise DispatchedWithoutTime(run.id)
            waited_s = (now - run.dispatched_at).total_seconds()
            detail: JsonObject = {"worker_id": worker_id, "queue_wait_s": waited_s}
            claimed = self._transitioner.fire(uow, run, RunEvent.CLAIM, update, detail=detail)
            uow.commit()
        return claimed
