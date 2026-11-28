"""The dead-letter consumer against a real RabbitMQ: every body comes out, none is rejected."""

import pytest

from core.broker import DEAD_QUEUE, DeadLetter, RunMessage
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_dead_letter_consumer import RabbitDeadLetterConsumer
from core.broker.run_message_codec import encode
from core.broker.tests.support import Rabbit, settled_depth
from core.types import new_run_id

pytestmark = pytest.mark.integration

RECEIVE_S = 5.0


def test_a_run_message_and_a_malformed_body_both_come_out_and_are_acked(rabbit: Rabbit) -> None:
    """The run ID is read where there is one; acked letters leave the queue for good."""
    run_id = new_run_id()
    rabbit.client.publish(DEAD_QUEUE, encode(RunMessage(run_id)), {"x-first-death-reason": "x"})
    rabbit.client.publish(DEAD_QUEUE, b"not a run", {})
    consumer = RabbitDeadLetterConsumer(RabbitClient(rabbit.url))
    letters: list[DeadLetter] = []
    try:
        while len(letters) < 2:
            letter = consumer.receive(RECEIVE_S)
            assert letter is not None
            letters.append(letter)
            consumer.ack(letter)
    finally:
        consumer.close()
    assert [(letter.run_id, letter.reason) for letter in letters] == [(run_id, "x"), (None, None)]
    assert settled_depth(rabbit.producer, DEAD_QUEUE, 0) == 0
