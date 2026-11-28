"""The protocol the scheduler drains the dead-letter queue through."""

from typing import Protocol

from core.broker.dto.dead_letter_dto import DeadLetter


class DeadLetterConsumer(Protocol):
    """Hands over the dead-letter queue's messages one at a time, malformed ones included."""

    def receive(self, timeout_s: float) -> DeadLetter | None:
        """Wait up to `timeout_s` for the next dead letter; `None` if none arrived."""
        ...

    def ack(self, letter: DeadLetter) -> None:
        """Take the dead letter off the queue for good."""
        ...

    def close(self) -> None:
        """Close the connection; a dead letter not yet acked stays on the queue."""
        ...
