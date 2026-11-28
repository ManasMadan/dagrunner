"""What a node asked a human to approve."""

from dataclasses import dataclass
from datetime import datetime

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    """What a node asked a human to approve, and when.

    `interrupt_id` is the ID LangGraph gave the pause; an approve hands it on with the decision.
    """

    node: str
    payload: JsonObject
    requested_at: datetime
    interrupt_id: str
