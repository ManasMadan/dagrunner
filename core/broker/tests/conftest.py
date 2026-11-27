"""A declared topology on a fresh vhost, with a producer, and a consumer for tests that ask."""

from collections.abc import Iterator

import pytest

from core.broker.declare_topology import declare_topology
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_consumer import RabbitConsumer
from core.broker.rabbit_producer import RabbitProducer
from core.broker.tests.support import (
    CONSUMER_TIMEOUT_S,
    DELIVERY_LIMIT,
    POOL,
    QUEUE,
    Rabbit,
)


@pytest.fixture
def rabbit(rabbit_url: str) -> Iterator[Rabbit]:
    """Declare the topology on a fresh vhost and hand out a client and a producer on it."""
    client = RabbitClient(rabbit_url)
    declare_topology(client, [POOL], DELIVERY_LIMIT, CONSUMER_TIMEOUT_S)
    yield Rabbit(rabbit_url, client, RabbitProducer(client))
    client.close()


@pytest.fixture
def consumer(rabbit: Rabbit) -> Iterator[RabbitConsumer]:
    """Consume the pool's queue on a connection of its own, as a worker does.

    It takes a message off the queue as soon as one is ready, so depth checks that expect a
    message to wait must run before this fixture or without it.
    """
    consumer = RabbitConsumer(RabbitClient(rabbit.url), QUEUE)
    yield consumer
    consumer.close()
