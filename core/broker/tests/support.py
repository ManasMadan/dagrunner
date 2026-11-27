"""The pool, limits and handles the RabbitMQ integration tests share."""

import time
from dataclasses import dataclass

from core.broker.queue_names import queue_for_pool
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_producer import RabbitProducer

POOL = "1c0.5m"
QUEUE = queue_for_pool(POOL)
DELIVERY_LIMIT = 5
CONSUMER_TIMEOUT_S = 1800.0
SETTLE_S = 5.0
POLL_S = 0.05


@dataclass(frozen=True)
class Rabbit:
    """What an integration test gets: the vhost URL, a raw client and a producer on it."""

    url: str
    client: RabbitClient
    producer: RabbitProducer


def settled_depth(producer: RabbitProducer, queue: str, expected: int) -> int:
    """Return a queue's depth once it reaches `expected`, or whatever it is after `SETTLE_S`.

    A quorum queue dead-letters a moment after the reject, so the dead-letter queue's depth is
    read after it has had the chance to settle.
    """
    deadline = time.monotonic() + SETTLE_S
    while (depth := producer.depth(queue)) != expected and time.monotonic() < deadline:
        time.sleep(POLL_S)
    return depth
