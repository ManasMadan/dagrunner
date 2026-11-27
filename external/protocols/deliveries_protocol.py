"""What the service needs from wherever deliveries are kept."""

from datetime import datetime
from typing import Protocol

from external.dto.stored_delivery_dto import JsonObject, StoredDelivery


class Deliveries(Protocol):
    """Stores deliveries and finds them by idempotency key."""

    def save(
        self, key: str, body: JsonObject, at: datetime, *, dedupe: bool = True
    ) -> tuple[StoredDelivery, bool]:
        """Store a delivery and return it with True, or the first with this key and False."""
        ...

    def find(self, key: str) -> StoredDelivery | None:
        """Return the first delivery with this key, or None."""
        ...

    def all(self) -> list[StoredDelivery]:
        """Return every delivery in the order it arrived."""
        ...
