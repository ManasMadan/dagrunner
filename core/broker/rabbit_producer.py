"""Publishes run messages to RabbitMQ."""

from core.broker.dto.run_message_dto import RunMessage
from core.broker.rabbit_client import RabbitClient
from core.broker.run_message_codec import encode

TRACEPARENT = "traceparent"


class RabbitProducer:
    """Publishes persistent, confirmed run messages, carrying the W3C traceparent as a header."""

    def __init__(self, client: RabbitClient) -> None:
        """Publish through `client`."""
        self._client = client

    def publish(self, queue: str, message: RunMessage, traceparent: str | None = None) -> None:
        """Publish one message; raise `PublishFailed` if the broker does not take it."""
        headers = {} if traceparent is None else {TRACEPARENT: traceparent}
        self._client.publish(queue, encode(message), headers)

    def depth(self, queue: str) -> int:
        """Return how many messages are ready on `queue`."""
        return self._client.depth(queue)
