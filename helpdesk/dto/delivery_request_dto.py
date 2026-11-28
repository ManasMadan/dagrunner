"""What the workflow asks the helpdesk to deliver to a ticket."""

from dataclasses import dataclass
from typing import Literal

from helpdesk.dto.action_taken_dto import ActionTaken

type DeliveryKind = Literal["acknowledgement", "reply"]
type Resolution = Literal["answered", "open", "closed"]


@dataclass(frozen=True, slots=True)
class DeliveryRequest:
    """A message for a ticket's thread: an acknowledgement, or a reply with its resolution, the
    action run before it and possibly no text at all."""

    ticket_id: str
    kind: DeliveryKind
    body: str | None
    resolution: Resolution | None
    decided_by: str | None
    action: ActionTaken | None = None
