"""Takes messages off the dead-letter queue, whatever their body."""

from core.broker.dto.dead_letter_dto import DeadLetter
from core.broker.errors.malformed_message_error import MalformedMessage
from core.broker.queue_names import DEAD_QUEUE
from core.broker.rabbit_client import Headers, RabbitClient
from core.broker.run_message_codec import decode


class RabbitDeadLetterConsumer:
    """Consumes `runs.dead` with a prefetch of one.

    Unlike `RabbitConsumer` it never rejects: the dead-letter queue has nowhere further to send
    a message, so a body that is not a run message is handed over too, with no run ID, to be
    logged and counted like the rest.
    """

    def __init__(self, client: RabbitClient) -> None:
        """Start consuming `runs.dead` on `client`; the consumer owns the client from here."""
        self._client = client
        self._pending: list[DeadLetter] = []
        client.consume(DEAD_QUEUE, self._on_message)

    def receive(self, timeout_s: float) -> DeadLetter | None:
        """Wait up to `timeout_s` for a dead letter; `None` on timeout."""
        self._client.process(0 if self._pending else timeout_s)
        return self._pending.pop(0) if self._pending else None

    def ack(self, letter: DeadLetter) -> None:
        """Take the dead letter off the queue for good."""
        self._client.ack(letter.tag)

    def close(self) -> None:
        """Close the connection; an unacked dead letter goes back on the queue."""
        self._client.close()

    def _on_message(self, tag: int, redelivered: bool, headers: Headers, body: bytes) -> None:
        """Keep the message with the run it names, if any, and RabbitMQ's reason for it."""
        try:
            run_id = decode(body).run_id
        except MalformedMessage:
            run_id = None
        self._pending.append(
            DeadLetter(
                tag, run_id, headers.get("x-first-death-queue"), headers.get("x-first-death-reason")
            )
        )
