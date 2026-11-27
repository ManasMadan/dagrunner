"""The protocol a worker takes runs off its pool's queue through."""

from typing import Protocol

from core.broker.dto.delivery_dto import Delivery


class Consumer(Protocol):
    """Hands a worker one delivery at a time from one queue."""

    def receive(self, timeout_s: float) -> Delivery | None:
        """Wait up to `timeout_s` for the next delivery; `None` if nothing usable arrived."""
        ...

    def ack(self, delivery: Delivery) -> None:
        """Take the delivery off the queue for good."""
        ...

    def reject(self, delivery: Delivery) -> None:
        """Put the delivery back on the queue; this counts toward the delivery limit."""
        ...

    def keepalive(self) -> None:
        """Service the connection while a delivery is held, so the broker sees we are alive."""
        ...

    def close(self) -> None:
        """Close the connection; a delivery not yet acked goes back on the queue."""
        ...
