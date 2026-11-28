"""The `helpdesk` workflow's reply pause payload, as the paused run shows it."""

from typing import Literal

from pydantic import BaseModel

from core.types import JsonObject
from helpdesk.dto.proposal_dto import Proposal


class ProposalAnswer(BaseModel):
    """What the review asked with: the turn, who the ticket waits on and what the assistant
    suggests sending. The actions done and declined it also carries are on the thread already,
    as notes, so they are not read here."""

    kind: Literal["reply"]
    turn: int
    waiting_on: Literal["admin", "customer"]
    customer_messages: int
    classification: JsonObject
    draft: str | None
    suggest_close: bool
    close_reason: str | None

    def dto(self) -> Proposal:
        """The proposal as the helpdesk passes it around."""
        return Proposal(
            turn=self.turn,
            waiting_on=self.waiting_on,
            customer_messages=self.customer_messages,
            classification=self.classification,
            draft=self.draft,
            suggest_close=self.suggest_close,
            close_reason=self.close_reason,
        )
