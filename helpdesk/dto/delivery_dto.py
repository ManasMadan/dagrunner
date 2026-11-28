"""A delivery the helpdesk has applied."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Delivery:
    """One delivery, kept under the caller's idempotency key so a repeat changes nothing."""

    id: str
    key: str
    ticket_id: str
    received_at: datetime
