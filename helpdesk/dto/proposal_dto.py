"""What a ticket's paused run proposes for the next turn."""

from dataclasses import dataclass
from typing import Literal

from core.types import JsonObject
from helpdesk.dto.proposed_action_dto import ProposedAction


@dataclass(frozen=True, slots=True)
class Proposal:
    """The review's payload: the turn it is for, who the ticket waits on, how many customer
    messages it was made from, and the draft, action and close it suggests."""

    turn: int
    waiting_on: Literal["admin", "customer"]
    customer_messages: int
    classification: JsonObject
    draft: str | None
    action: ProposedAction | None
    suggest_close: bool
    close_reason: str | None
