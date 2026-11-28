"""What a ticket's paused run proposes to send for the next turn."""

from dataclasses import dataclass
from typing import Literal

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class Proposal:
    """The reply pause's payload: the turn it is for, who the ticket waits on, how many
    customer messages it was made from, and the draft and close it suggests."""

    turn: int
    waiting_on: Literal["admin", "customer"]
    customer_messages: int
    classification: JsonObject
    draft: str | None
    suggest_close: bool
    close_reason: str | None
