"""The heartbeat operation: a worker says it still holds a run, and learns whether it does."""

from core.clock import Clock
from core.types import RunId
from modules.runs.dto.heartbeat_dto import Heartbeat
from modules.runs.enums.run_state import RunState
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWorkFactory
from modules.runs.services.pinned_snapshot import pinned_snapshot


class HeartbeatRun:
    """Stamps `heartbeat_at` on a run while it is `running` in the worker's segment.

    The answer is what the worker acts on: carry on (with what it needs to watch the node
    timeout), stop the child for a cancel, or stop it and record nothing because the run moved on.
    """

    def __init__(self, uow_factory: RunsUnitOfWorkFactory, clock: Clock) -> None:
        """Keep the transaction source and the clock."""
        self._uow_factory = uow_factory
        self._clock = clock

    def execute(self, run_id: RunId, segment: int) -> Heartbeat:
        """Beat for `segment` of the run and say whether the worker still owns it."""
        with self._uow_factory() as uow:
            owned = uow.runs.update_owned(run_id, segment, {"heartbeat_at": self._clock.now()})
            run = uow.runs.get(run_id)
            if not owned or run is None:
                cancelling = (
                    run is not None and run.state is RunState.CANCELLING and run.segment == segment
                )
                return Heartbeat("cancelling" if cancelling else "lost", None, None)
            snapshot = pinned_snapshot(uow, run)
            uow.commit()
        timeouts = [snapshot.nodes[node].timeout_s for node in run.current_nodes]
        return Heartbeat("owned", run.step_started_at, min(timeouts, default=None))
