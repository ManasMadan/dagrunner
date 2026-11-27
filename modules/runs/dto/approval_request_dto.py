"""What a node asked a human to approve."""

from dataclasses import dataclass
from datetime import datetime

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """What a node asked a human to approve, and when."""

    node: str
    payload: JsonObject
    requested_at: datetime
