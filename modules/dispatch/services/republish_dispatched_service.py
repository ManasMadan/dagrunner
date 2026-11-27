"""The republish operation: publish again a run left `dispatched` with no message."""

from collections.abc import Sequence
from datetime import datetime, timedelta

from core.broker import BrokerError, Producer, PublishFailed, RunMessage
from core.clock import Clock
from core.logging import setup_logger
from modules.dispatch.protocols.router_protocol import Router
from modules.runs import RunsUnitOfWorkFactory

logger = setup_logger(__name__)


class RepublishDispatched:
    """For each pool whose queue is empty, publishes again the runs dispatched too long ago.

    A publish that failed after its dispatch was committed leaves a run `dispatched` with no
    message (spec section 15). An empty queue with a run that has waited `republish_after_s`
    is that case, or a message a worker holds but has not claimed yet; a duplicate is harmless,
    because the claim is guarded. Republishing does not refresh `dispatched_at`, so while a
    worker holds a message unacknowledged the run is published again every round; the extra
    copies are dropped at the claim. A pool whose depth cannot be read, or a publish that
    fails, is logged and passed over, and the next round tries again.
    """

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        clock: Clock,
        producer: Producer,
        router: Router,
        pools: Sequence[str],
        republish_after_s: float,
        batch: int = 100,
    ) -> None:
        """Keep the transaction source, the clock, the producer, the router and the pools."""
        self._uow_factory = uow_factory
        self._clock = clock
        self._producer = producer
        self._router = router
        self._pools = tuple(pools)
        self._republish_after_s = republish_after_s
        self._batch = batch

    def execute(self) -> int:
        """Republish what each empty pool queue is missing; return how many were published."""
        before = self._clock.now() - timedelta(seconds=self._republish_after_s)
        return sum(self._republish_pool(pool, before) for pool in self._pools)

    def _republish_pool(self, pool: str, before: datetime) -> int:
        """Republish one pool's waiting runs if its queue is empty; return how many went out."""
        queue = self._router.queue_for(pool)
        try:
            depth = self._producer.depth(queue)
        except BrokerError:
            logger.exception("queue_depth_failed", pool=pool)
            return 0
        if depth > 0:
            return 0
        # Read in a short transaction of its own, so no row stays locked over a publish.
        with self._uow_factory() as uow:
            waiting = uow.runs.select_dispatched_before(pool, before, self._batch)
        published = 0
        for run in waiting:
            try:
                self._producer.publish(queue, RunMessage(run.id), run.traceparent)
            except PublishFailed:
                logger.exception("republish_failed", pool=pool, run_id=str(run.id))
                continue
            published += 1
        return published
