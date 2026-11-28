"""The dispatch operation: send ready runs to their pool's queue as the node limits allow."""

from collections.abc import Sequence
from datetime import datetime

from core.broker import Producer, PublishFailed, RunMessage
from core.clock import Clock
from core.logging import setup_logger
from core.types import RunId
from modules.dispatch.protocols.dispatch_unit_of_work_protocol import DispatchUnitOfWorkFactory
from modules.dispatch.protocols.router_protocol import Router
from modules.dispatch.services.limit_gate import LimitGate
from modules.runs import Run, RunEvent, RunState, Transitioner, fired_under_lock
from modules.workflows import WorkflowSnapshot

logger = setup_logger(__name__)

type Candidate = tuple[Run, WorkflowSnapshot | None]


class DispatchRuns:
    """Fires `dispatch` on ready runs, oldest first, publishing each once it is committed.

    A run whose node limit is full is passed over and stays `ready`; the runs behind it may
    start at other nodes, so they still go.
    """

    def __init__(
        self,
        uow_factory: DispatchUnitOfWorkFactory,
        transitioner: Transitioner,
        gate: LimitGate,
        producer: Producer,
        router: Router,
        clock: Clock,
        batch: int = 100,
    ) -> None:
        """Keep the transaction source, the transitioner, the gate, the producer, the router
        and the clock. `batch` is how many ready runs one page reads."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._gate = gate
        self._producer = producer
        self._router = router
        self._clock = clock
        self._batch = batch

    def execute(self) -> int:
        """Dispatch every ready run that fits, a page at a time; return how many were dispatched.

        A page is read in a transaction of its own and each run is dispatched in another, so no
        transaction holds the rows or the advisory locks of more than one run.
        """
        moved = 0
        after: tuple[datetime, RunId] | None = None
        while True:
            page = self._page(after)
            moved += sum(self._contained(run, snapshot) for run, snapshot in page)
            if len(page) < self._batch:
                return moved
            last, _ = page[-1]
            after = (last.created_at, last.id)

    def _page(self, after: tuple[datetime, RunId] | None) -> list[Candidate]:
        """Read one page of ready runs, each with the snapshot of the version it is pinned to."""
        with self._uow_factory() as uow:
            runs: Sequence[Run] = uow.runs.select_ready(self._batch, after)
            return [
                (run, uow.workflows.get(run.workflow_name, run.workflow_version)) for run in runs
            ]

    def _contained(self, run: Run, snapshot: WorkflowSnapshot | None) -> int:
        """Consider one run, logging and passing over one that raises.

        Runs go oldest first, so a run that raises on every pass would otherwise stop every
        run behind it from ever being dispatched. Its transaction has already rolled back.
        """
        try:
            return self._consider(run, snapshot)
        except Exception:
            logger.exception("dispatch_run_failed", run_id=str(run.id))
            return 0

    def _consider(self, run: Run, snapshot: WorkflowSnapshot | None) -> int:
        """Dispatch and publish one run if it fits; return 1 when it moved, else 0.

        The page's copy of the run may be stale by now: another dispatcher can have sent it,
        a worker run a segment and handed it off, and it be `ready` again at other nodes on
        another pool. The state guard alone would let that through, so I read the run again
        under its row lock and decide the node limit and the queue from that copy.
        """
        if snapshot is None:
            # Every run is created from a stored snapshot, so this is a broken row. I pass it
            # over rather than raise, so it cannot hold back the runs behind it; it is logged
            # again on every pass until someone fixes it.
            logger.error("ready_run_cannot_be_placed", run_id=str(run.id), pool=run.pool)
            return 0
        with self._uow_factory() as uow:
            fresh = uow.runs.get(run.id, for_update=True)
            if fresh is None or fresh.state is not RunState.READY:
                return 0
            if fresh.pool is None:
                # Every event into `ready` sets a pool, so this too is a broken row.
                logger.error("ready_run_cannot_be_placed", run_id=str(run.id), pool=None)
                return 0
            if self._gate.blocked_by(uow, fresh, snapshot) is not None:
                return 0
            moved = self._transitioner.fire(
                uow, fresh, RunEvent.DISPATCH, {"dispatched_at": self._clock.now()}
            )
            sent = fired_under_lock(moved, run.id)
            uow.commit()
        self._publish(sent, fresh.pool)
        return 1

    def _publish(self, run: Run, pool: str) -> None:
        """Publish a committed run to its pool's queue.

        It runs after the commit, so a worker never claims a run still `ready`. A publish that
        fails is logged: the run stays `dispatched` with no message, and the scheduler's
        republish job sends it again.
        """
        try:
            self._producer.publish(
                self._router.queue_for(pool), RunMessage(run.id), run.traceparent
            )
        except PublishFailed as error:
            logger.warning("publish_failed", run_id=str(run.id), pool=pool, error=error.message)
