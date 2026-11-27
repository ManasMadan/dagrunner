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
from modules.runs import Run, RunEvent, Transitioner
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
            moved += sum(self._consider(run, snapshot) for run, snapshot in page)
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

    def _consider(self, run: Run, snapshot: WorkflowSnapshot | None) -> int:
        """Dispatch and publish one run if it fits; return 1 when it moved, else 0."""
        if snapshot is None or run.pool is None:
            # Every run is created from a stored snapshot and every event into `ready` sets a
            # pool, so this is a broken row. I pass it over rather than raise, so it cannot hold
            # back the runs behind it; it is logged again on every pass until someone fixes it.
            logger.error("ready_run_cannot_be_placed", run_id=str(run.id), pool=run.pool)
            return 0
        with self._uow_factory() as uow:
            if self._gate.blocked_by(uow, run, snapshot) is not None:
                return 0
            # The guarded update finds nothing if the run left `ready` since it was read.
            sent = self._transitioner.fire(
                uow, run, RunEvent.DISPATCH, {"dispatched_at": self._clock.now()}
            )
            uow.commit()
        if sent is None:
            return 0
        self._publish(run, run.pool)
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
