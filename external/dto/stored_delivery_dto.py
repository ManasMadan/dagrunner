"""One delivery the service has stored, and the JSON types its body is made of."""

from dataclasses import dataclass
from datetime import datetime

# The service keeps its own JSON types rather than dagrunner's: it stands in for someone else's
# system, which shares nothing with ours but the wire format.
type JsonValue = bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None
type JsonObject = dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class StoredDelivery:
    """One call the service accepted: its ID, the caller's idempotency key and what it sent."""

    id: str
    key: str
    body: JsonObject
    received_at: datetime
