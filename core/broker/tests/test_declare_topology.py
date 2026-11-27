"""The queues `declare_topology` creates, read back through the management API."""

import pytest

from core.broker import DEAD_QUEUE, RunMessage
from core.broker.declare_topology import declare_topology
from core.broker.tests.support import (
    CONSUMER_TIMEOUT_S,
    DELIVERY_LIMIT,
    POOL,
    QUEUE,
    Rabbit,
)
from core.types import new_run_id
from tests.support.rabbit import RabbitManagement, vhost_of

pytestmark = pytest.mark.integration


def test_queues_are_quorum_with_the_limit_and_the_consumer_timeout(
    rabbit: Rabbit, rabbit_management: RabbitManagement
) -> None:
    """A pool queue is a durable quorum queue with the limit, the timeout and dead-lettering."""
    queue = rabbit_management.queue(vhost_of(rabbit.url), QUEUE)

    assert queue["type"] == "quorum"
    assert queue["durable"] is True
    assert queue["arguments"] == {
        "x-queue-type": "quorum",
        "x-delivery-limit": DELIVERY_LIMIT,
        "x-consumer-timeout": int(CONSUMER_TIMEOUT_S * 1000),
        "x-dead-letter-exchange": "",
        "x-dead-letter-routing-key": DEAD_QUEUE,
    }


def test_the_dead_letter_queue_is_a_durable_quorum_queue(
    rabbit: Rabbit, rabbit_management: RabbitManagement
) -> None:
    """Dead letters are kept as safely as live messages."""
    queue = rabbit_management.queue(vhost_of(rabbit.url), DEAD_QUEUE)

    assert queue["type"] == "quorum"
    assert queue["durable"] is True


def test_declare_topology_twice_is_fine(rabbit: Rabbit) -> None:
    """Declaring again, as every `setup` run does, changes nothing and loses no message."""
    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))

    declare_topology(rabbit.client, [POOL], DELIVERY_LIMIT, CONSUMER_TIMEOUT_S)

    assert rabbit.producer.depth(QUEUE) == 1
