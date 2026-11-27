"""Takes run messages off one RabbitMQ queue, one at a time."""

from core.broker.dto.delivery_dto import Delivery
from core.broker.errors.malformed_message_error import MalformedMessage
from core.broker.rabbit_client import Headers, RabbitClient
from core.broker.rabbit_producer import TRACEPARENT
from core.broker.run_message_codec import SHOWN_BODY_BYTES, decode
from core.logging import setup_logger

logger = setup_logger(__name__)


class RabbitConsumer:
    """Consumes one queue with a prefetch of one, so a worker never holds a run it is not on.

    A body that is not a run message is rejected without requeue, which dead-letters it at
    once: no worker could ever do anything with it.
    """

    def __init__(self, client: RabbitClient, queue: str) -> None:
        """Start consuming `queue` on `client`; the consumer owns the client from here."""
        self._client = client
        self._pending: list[Delivery] = []
        client.consume(queue, self._on_message)

    def receive(self, timeout_s: float) -> Delivery | None:
        """Wait up to `timeout_s` for a delivery.

        It returns `None` on timeout and also as soon as a malformed message has been set
        aside, so a caller simply asks again.
        """
        self._client.process(0 if self._pending else timeout_s)
        return self._pending.pop(0) if self._pending else None

    def ack(self, delivery: Delivery) -> None:
        """Take the delivery off the queue for good."""
        self._client.ack(delivery.tag)

    def reject(self, delivery: Delivery) -> None:
        """Put the delivery back on the queue.

        This is `basic.reject`, not `basic.nack`: since RabbitMQ 4.3 a requeue through
        `basic.nack` no longer counts toward the delivery limit, and the limit is the backstop
        for a message that crashes workers before they can claim it.
        """
        self._client.reject(delivery.tag, requeue=True)

    def keepalive(self) -> None:
        """Service the connection without waiting, so heartbeats flow while a run is held."""
        self._client.process(0)

    def close(self) -> None:
        """Close the connection; a delivery not yet acked goes back on the queue."""
        self._client.close()

    def _on_message(self, tag: int, redelivered: bool, headers: Headers, body: bytes) -> None:
        """Turn a raw message into a delivery, or dead-letter it if it is not a run message."""
        try:
            message = decode(body)
        except MalformedMessage:
            logger.warning(
                "malformed message dead-lettered",
                delivery_tag=tag,
                body=repr(body[:SHOWN_BODY_BYTES]),
            )
            self._client.reject(tag, requeue=False)
            return
        self._pending.append(Delivery(tag, message, headers.get(TRACEPARENT), redelivered))
