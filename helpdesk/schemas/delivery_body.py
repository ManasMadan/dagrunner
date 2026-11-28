"""The body of `POST /deliveries`."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from helpdesk.dto.delivery_request_dto import DeliveryRequest


class DeliveryBody(BaseModel):
    """A message the workflow delivers to a ticket: an acknowledgement with no resolution, or a
    reply with one."""

    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1)
    kind: Literal["acknowledgement", "reply"]
    body: str = Field(min_length=1)
    resolution: Literal["answered", "open", "closed"] | None
    decided_by: str | None

    @model_validator(mode="after")
    def _resolution_matches_kind(self) -> Self:
        """A reply says how it resolves the ticket; an acknowledgement resolves nothing."""
        if (self.kind == "reply") != (self.resolution is not None):
            msg = "a reply needs a resolution and an acknowledgement must not have one"
            raise ValueError(msg)
        return self

    def request(self) -> DeliveryRequest:
        """The delivery as the repository takes it."""
        return DeliveryRequest(
            self.ticket_id, self.kind, self.body, self.resolution, self.decided_by
        )
