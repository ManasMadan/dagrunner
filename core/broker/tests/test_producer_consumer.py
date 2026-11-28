"""The producer and consumer against a real RabbitMQ: delivery, requeue and dead-lettering."""

import time

import pytest
from pydantic import TypeAdapter

from core.broker import DEAD_QUEUE, Consumer, PublishFailed, RunMessage
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_consumer import RabbitConsumer
from core.broker.tests.support import (
    DELIVERY_LIMIT,
    QUEUE,
    Rabbit,
    settled_depth,
)
from core.types import new_run_id

pytestmark = pytest.mark.integration

RECEIVE_S = 5.0
# Long enough that a dead-lettered message is not mistaken for a quiet queue mid-requeue.
QUIET_S = 3.0
KEEPALIVE_FOR_S = 3.0
KEEPALIVE_EVERY_S = 0.2
LOG_LINE = TypeAdapter(dict[str, object])
TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"


def reject_until_gone(consumer: Consumer) -> int:
    """Reject every delivery until the queue stays quiet, and count the deliveries."""
    deliveries = 0
    while (delivery := consumer.receive(QUIET_S)) is not None:
        deliveries += 1
        consumer.reject(delivery)
    return deliveries


def test_publish_receive_ack(rabbit: Rabbit) -> None:
    """The run ID and the traceparent arrive, and an acked message is gone for good."""
    run_id = new_run_id()
    rabbit.producer.publish(QUEUE, RunMessage(run_id), traceparent=TRACEPARENT)
    assert rabbit.producer.depth(QUEUE) == 1

    consumer = RabbitConsumer(RabbitClient(rabbit.url), QUEUE)
    try:
        delivery = consumer.receive(RECEIVE_S)
        assert delivery is not None
        assert delivery.message == RunMessage(run_id)
        assert delivery.traceparent == TRACEPARENT
        assert not delivery.redelivered
        consumer.ack(delivery)
    finally:
        consumer.close()

    assert rabbit.producer.depth(QUEUE) == 0


def test_an_unacked_message_goes_back_when_the_consumer_closes(rabbit: Rabbit) -> None:
    """A worker that dies holding a message does not lose it."""
    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))
    consumer = RabbitConsumer(RabbitClient(rabbit.url), QUEUE)
    assert consumer.receive(RECEIVE_S) is not None

    consumer.close()

    assert settled_depth(rabbit.producer, QUEUE, 1) == 1


def test_reject_puts_the_message_back(rabbit: Rabbit, consumer: RabbitConsumer) -> None:
    """A rejected message comes back, marked as redelivered."""
    run_id = new_run_id()
    rabbit.producer.publish(QUEUE, RunMessage(run_id))

    first = consumer.receive(RECEIVE_S)
    assert first is not None
    assert first.traceparent is None
    consumer.reject(first)

    second = consumer.receive(RECEIVE_S)
    assert second is not None
    assert second.message == RunMessage(run_id)
    assert second.redelivered


def test_a_message_rejected_past_the_limit_is_dead_lettered(
    rabbit: Rabbit, consumer: RabbitConsumer
) -> None:
    """A message that keeps being rejected ends up on the dead-letter queue.

    RabbitMQ 4.4 counts each `basic.reject` with requeue as a failed delivery and dead-letters
    the message once that count passes the limit, so it is delivered one more time than the
    limit.
    """
    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))

    assert reject_until_gone(consumer) == DELIVERY_LIMIT + 1
    assert rabbit.producer.depth(QUEUE) == 0
    assert settled_depth(rabbit.producer, DEAD_QUEUE, 1) == 1


def test_a_message_whose_workers_keep_crashing_is_dead_lettered(rabbit: Rabbit) -> None:
    """A worker that dies holding a message counts as a failed delivery, like a reject.

    This is the backstop the limit exists for: a message that kills its worker before the
    claim, every time.
    """
    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))

    for _ in range(DELIVERY_LIMIT + 1):
        consumer = RabbitConsumer(RabbitClient(rabbit.url), QUEUE)
        try:
            assert consumer.receive(RECEIVE_S) is not None
        finally:
            consumer.close()

    assert settled_depth(rabbit.producer, DEAD_QUEUE, 1) == 1
    assert rabbit.producer.depth(QUEUE) == 0


def test_a_malformed_body_is_dead_lettered_and_receive_returns_none(
    rabbit: Rabbit, consumer: RabbitConsumer, capsys: pytest.CaptureFixture[str]
) -> None:
    """A body that is not a run message is dead-lettered at once, never handed to the worker."""
    rabbit.client.publish(QUEUE, b"not a run message", headers={})

    assert consumer.receive(RECEIVE_S) is None
    assert rabbit.producer.depth(QUEUE) == 0
    assert settled_depth(rabbit.producer, DEAD_QUEUE, 1) == 1
    [line] = capsys.readouterr().out.splitlines()
    logged = LOG_LINE.validate_json(line)
    assert (logged["event"], logged["level"]) == ("malformed_message_dead_lettered", "warning")
    assert logged["body"] == "b'not a run message'"
    assert isinstance(logged["delivery_tag"], int)


def test_receive_returns_none_when_nothing_arrives(consumer: RabbitConsumer) -> None:
    """An empty queue gives `None` once the timeout passes."""
    assert consumer.receive(0.2) is None


def test_the_consumer_holds_one_message_at_a_time(rabbit: Rabbit, consumer: RabbitConsumer) -> None:
    """With a prefetch of one, a second message waits on the queue while the first is held."""
    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))
    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))

    held = consumer.receive(RECEIVE_S)
    assert held is not None
    consumer.keepalive()
    assert rabbit.producer.depth(QUEUE) == 1

    consumer.ack(held)
    assert consumer.receive(RECEIVE_S) is not None


def test_keepalive_holds_a_delivery_past_missed_heartbeats(rabbit: Rabbit) -> None:
    """With a one-second heartbeat, calling keepalive keeps the connection, so the ack lands."""
    rabbit.producer.publish(QUEUE, RunMessage(new_run_id()))
    consumer = RabbitConsumer(RabbitClient(f"{rabbit.url}?heartbeat=1"), QUEUE)
    try:
        held = consumer.receive(RECEIVE_S)
        assert held is not None
        deadline = time.monotonic() + KEEPALIVE_FOR_S
        while time.monotonic() < deadline:
            consumer.keepalive()
            time.sleep(KEEPALIVE_EVERY_S)
        consumer.ack(held)
    finally:
        consumer.close()

    assert rabbit.producer.depth(QUEUE) == 0


def test_publish_to_a_queue_that_does_not_exist_fails(rabbit: Rabbit) -> None:
    """A message no queue would take is refused with `PublishFailed`, not silently dropped."""
    with pytest.raises(PublishFailed):
        rabbit.producer.publish("runs.nowhere", RunMessage(new_run_id()))
