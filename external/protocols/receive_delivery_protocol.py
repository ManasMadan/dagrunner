"""The operation that receives one delivery."""

from typing import Protocol

from external.dto.stored_delivery_dto import JsonObject, StoredDelivery


class DeliveryReceiver(Protocol):
    """Stores a delivery once per key, unless the fault switches say otherwise."""

    def execute(self, key: str, body: JsonObject) -> tuple[StoredDelivery, bool]:
        """Store the delivery and return it with True, or the first with this key and False."""
        ...
