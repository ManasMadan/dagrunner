"""The client keeps a connection usable: it reconnects once, and no pika error escapes it."""

import time

import pika
import pytest
from testcontainers.community.rabbitmq import RabbitMqContainer

from core.broker import BrokerError, BrokerUnavailable, RunMessage
from core.broker.rabbit_client import RabbitClient, string_headers
from core.broker.rabbit_consumer import RabbitConsumer
from core.broker.rabbit_producer import RabbitProducer
from core.broker.tests.support import QUEUE, Rabbit
from core.types import new_run_id
from tests.support.rabbit import close_connections, vhost_of

IDLE_S = 3.0
RECEIVE_S = 5.0


def test_only_string_headers_are_kept() -> None:
    """A header of another type is dropped rather than handed on, and no headers is empty."""
    assert string_headers({"traceparent": "00-a-b-01", "x-death": [1], "count": 5}) == {
        "traceparent": "00-a-b-01"
    }
    assert string_headers(None) == {}


@pytest.mark.integration
def test_an_idle_producer_reconnects_and_publishes(rabbit: Rabbit) -> None:
    """The broker drops a connection that misses its heartbeats; the next publish reconnects."""
    client = RabbitClient(f"{rabbit.url}?heartbeat=1")
    try:
        time.sleep(IDLE_S)
        RabbitProducer(client).publish(QUEUE, RunMessage(new_run_id()))
        assert client.depth(QUEUE) == 1
    finally:
        client.close()


@pytest.mark.integration
def test_the_depth_of_a_missing_queue_fails_and_the_client_keeps_working(
    rabbit: Rabbit, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing queue fails at once without a reconnect; the next call opens a new channel."""
    opened: list[object] = []
    connect = pika.BlockingConnection

    def counting(parameters: pika.URLParameters) -> pika.BlockingConnection:
        opened.append(parameters)
        return connect(parameters)

    monkeypatch.setattr(pika, "BlockingConnection", counting)
    with pytest.raises(BrokerError, match=r"runs\.nowhere"):
        rabbit.client.depth("runs.nowhere")
    assert opened == []

    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))
    assert rabbit.producer.depth(QUEUE) == 1
    assert len(opened) == 1


@pytest.mark.integration
def test_a_dropped_connection_surfaces_from_receive_as_a_broker_error(
    rabbit: Rabbit, rabbitmq: RabbitMqContainer
) -> None:
    """A worker learns the broker went away from a `BrokerError`, never a pika exception."""
    consumer = RabbitConsumer(RabbitClient(rabbit.url), QUEUE)
    try:
        close_connections(rabbitmq, vhost_of(rabbit.url))
        with pytest.raises(BrokerUnavailable):
            consumer.receive(RECEIVE_S)
    finally:
        consumer.close()


@pytest.mark.integration
def test_close_twice_is_fine(rabbit: Rabbit) -> None:
    """Closing an already closed client does nothing."""
    client = RabbitClient(rabbit.url)
    client.close()
    client.close()


@pytest.mark.integration
def test_a_broker_that_cannot_be_reached_is_broker_unavailable() -> None:
    """Connecting to nothing fails with `BrokerUnavailable`."""
    with pytest.raises(BrokerUnavailable):
        RabbitClient("amqp://guest:guest@127.0.0.1:1/%2F?connection_attempts=1")
