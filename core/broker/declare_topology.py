"""The queues dagrunner needs: one quorum queue per pool and the dead-letter queue."""

from collections.abc import Iterable

from core.broker.queue_names import DEAD_QUEUE, queue_for_pool
from core.broker.rabbit_client import RabbitClient

MS_PER_S = 1000


def declare_topology(
    client: RabbitClient, pools: Iterable[str], delivery_limit: int, consumer_timeout_s: float
) -> None:
    """Declare the dead-letter queue and a queue per pool. Running it again changes nothing.

    A pool queue is a quorum queue. A message rejected more than `delivery_limit` times, or
    rejected without requeue, goes to `runs.dead` through the default exchange. The consumer
    timeout is set per queue and must outlast the longest segment, or the broker closes the
    channel of a worker that is still busy.
    """
    client.declare_queue(DEAD_QUEUE, {"x-queue-type": "quorum"})
    for pool in pools:
        client.declare_queue(
            queue_for_pool(pool),
            {
                "x-queue-type": "quorum",
                "x-delivery-limit": delivery_limit,
                "x-consumer-timeout": int(consumer_timeout_s * MS_PER_S),
                "x-dead-letter-exchange": "",
                "x-dead-letter-routing-key": DEAD_QUEUE,
            },
        )
