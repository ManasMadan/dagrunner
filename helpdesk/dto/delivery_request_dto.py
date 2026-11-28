"""What the workflow asks the helpdesk to deliver to a ticket."""

from dataclasses import dataclass
from typing import Literal

type DeliveryKind = Literal["acknowledgement", "reply"]
type Resolution = Literal["answered", "open", "closed"]


@dataclass(frozen=True, slots=True)
class DeliveryRequest:
    """A message for a ticket's thread: an acknowledgement, or a reply with its resolution."""

    ticket_id: str
    kind: DeliveryKind
    body: str
    resolution: Resolution | None
    decided_by: str | None
