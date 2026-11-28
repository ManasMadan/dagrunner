"""The body of `POST /deliveries`."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from helpdesk.dto.delivery_request_dto import DeliveryRequest
from helpdesk.schemas.action_outcome_body import ActionOutcomeBody


class DeliveryBody(BaseModel):
    """What the workflow delivers to a ticket: an acknowledgement with text and nothing else, a
    reply with a resolution and maybe no text, or a tool's outcome with no text and no
    resolution."""

    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1)
    kind: Literal["acknowledgement", "reply", "action"]
    body: str | None = Field(min_length=1)
    resolution: Literal["answered", "open", "closed"] | None
    decided_by: str | None
    action: ActionOutcomeBody | None = None

    @model_validator(mode="after")
    def _fields_match_kind(self) -> Self:
        """Each kind carries only its own fields."""
        if self.kind == "reply" and (self.resolution is None or self.action is not None):
            msg = "a reply needs a resolution and has no action"
            raise ValueError(msg)
        if self.kind == "acknowledgement" and (
            self.body is None or self.resolution is not None or self.action is not None
        ):
            msg = "an acknowledgement has a body and no resolution or action"
            raise ValueError(msg)
        if self.kind == "action" and (
            self.action is None or self.body is not None or self.resolution is not None
        ):
            msg = "an action has an action and no body or resolution"
            raise ValueError(msg)
        return self

    def request(self) -> DeliveryRequest:
        """The delivery as the repository takes it."""
        return DeliveryRequest(
            self.ticket_id,
            self.kind,
            self.body,
            self.resolution,
            self.decided_by,
            None if self.action is None else self.action.dto(),
        )
