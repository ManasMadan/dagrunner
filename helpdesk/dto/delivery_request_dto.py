"""What the workflow asks the helpdesk to deliver to a ticket."""

from dataclasses import dataclass
from typing import Literal

from helpdesk.dto.action_outcome_dto import ActionOutcome

type DeliveryKind = Literal["acknowledgement", "reply", "action"]
type Resolution = Literal["answered", "open", "closed"]


@dataclass(frozen=True, slots=True)
class DeliveryRequest:
    """Something for a ticket's thread: an acknowledgement, a reply with its resolution and
    possibly no text at all, or the outcome of a tool the admin decided."""

    ticket_id: str
    kind: DeliveryKind
    body: str | None
    resolution: Resolution | None
    decided_by: str | None
    action: ActionOutcome | None = None
