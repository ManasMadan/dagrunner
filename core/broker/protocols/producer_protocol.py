"""The protocol the operations publish runs through."""

from typing import Protocol

from core.broker.dto.run_message_dto import RunMessage


class Producer(Protocol):
    """Publishes run messages to a pool's queue.

    An implementation must be safe to share between threads: the API serves requests on
    several threads and they all publish through one producer.
    """

    def publish(self, queue: str, message: RunMessage, traceparent: str | None = None) -> None:
        """Publish one message, persistent and confirmed; raise `PublishFailed` if not taken."""
        ...

    def depth(self, queue: str) -> int:
        """Return how many messages are ready on a queue, not counting ones being worked on."""
        ...
