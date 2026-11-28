"""The dead-worker check: record a segment whose worker went silent as having failed."""

from datetime import timedelta

from core.clock import Clock
from core.logging import setup_logger
from modules.runs import (
    Cancelled,
    CompleteSegment,
    NodeFailed,
    Run,
    RunState,
    RunsUnitOfWorkFactory,
    SegmentOutcome,
)
from modules.workers.errors.worker_lost_error import WorkerLost

logger = setup_logger(__name__)


class ReapDeadWorkers:
    """Completes the segment of each run whose heartbeat is older than the timeout.

    A `running` run gets a retryable `worker_lost` failure charged to the nodes it was running,
    and a `cancelling` run is confirmed cancelled. It goes through `CompleteSegment`, so a dead
    worker is handled by the same code, and the same segment guard, as any other outcome: a
    worker that was only slow and reports later changes nothing.

    Between reading the stale runs and completing each, a worker that was only slow may send a
    heartbeat. `CompleteSegment` guards on the segment, not on the heartbeat, so that late
    heartbeat is overridden and the segment still fails as `worker_lost`. The window is one
    short transaction wide, and the worker then hears `lost` and stops, so I accept it.

    Each run completes in its own transaction, and one that raises is logged and passed over,
    so a single broken row cannot stop every other dead worker's run from being recovered.
    """

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        clock: Clock,
        heartbeat_timeout_s: float,
        complete: CompleteSegment,
        batch: int = 100,
    ) -> None:
        """Keep the transaction source, the clock, the timeout and `CompleteSegment`."""
        self._uow_factory = uow_factory
        self._clock = clock
        self._heartbeat_timeout_s = heartbeat_timeout_s
        self._complete = complete
        self._batch = batch

    def execute(self) -> int:
        """Complete every stale segment and return how many were recorded."""
        cutoff = self._clock.now() - timedelta(seconds=self._heartbeat_timeout_s)
        # A short transaction of its own: `CompleteSegment` locks each row again in its own,
        # and would wait on this one if it were still open.
        with self._uow_factory() as uow:
            stale = uow.runs.select_stale(cutoff, self._batch)
        return sum(self._reap(run) for run in stale)

    def _reap(self, run: Run) -> bool:
        """Complete one stale segment; say whether it was recorded."""
        try:
            return self._complete.execute(run.id, run.segment, self._outcome(run)) is not None
        except Exception:
            logger.exception("reap_dead_worker_failed", run_id=str(run.id))
            return False

    def _outcome(self, run: Run) -> SegmentOutcome:
        """What the silent worker's segment is recorded as."""
        if run.state is RunState.CANCELLING:
            return Cancelled()
        return NodeFailed(None, WorkerLost(self._heartbeat_timeout_s))
