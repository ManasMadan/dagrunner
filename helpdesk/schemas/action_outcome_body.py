"""The action part of a `POST /deliveries` body."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from helpdesk.dto.action_outcome_dto import ActionOutcome


class ActionOutcomeBody(BaseModel):
    """The tool the admin decided, its label, whether it ran or was declined, and the outside
    service's reference when it ran."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    label: str = Field(min_length=1)
    outcome: Literal["done", "declined"]
    reference: str | None = Field(min_length=1)

    @model_validator(mode="after")
    def _reference_matches_outcome(self) -> Self:
        """A tool that ran has the outside service's reference; a declined one has none."""
        if (self.outcome == "done") != (self.reference is not None):
            msg = "a done action has a reference and a declined one has none"
            raise ValueError(msg)
        return self

    def dto(self) -> ActionOutcome:
        """The action as the repository takes it."""
        return ActionOutcome(self.tool, self.label, self.outcome, self.reference)
