"""The body of `POST /deliveries`."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from helpdesk.dto.delivery_request_dto import DeliveryRequest
from helpdesk.schemas.action_taken_body import ActionTakenBody


class DeliveryBody(BaseModel):
    """A message the workflow delivers to a ticket: an acknowledgement with text and nothing
    else, or a reply with a resolution, maybe an action, and maybe no text."""

    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1)
    kind: Literal["acknowledgement", "reply"]
    body: str | None = Field(min_length=1)
    resolution: Literal["answered", "open", "closed"] | None
    decided_by: str | None
    action: ActionTakenBody | None = None

    @model_validator(mode="after")
    def _fields_match_kind(self) -> Self:
        """A reply says how it resolves the ticket; an acknowledgement says something and
        resolves nothing."""
        if self.kind == "reply" and self.resolution is None:
            msg = "a reply needs a resolution"
            raise ValueError(msg)
        if self.kind == "acknowledgement" and (
            self.body is None or self.resolution is not None or self.action is not None
        ):
            msg = "an acknowledgement has a body and no resolution or action"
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
