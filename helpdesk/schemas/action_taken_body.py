"""The action part of a `POST /deliveries` body."""

from pydantic import BaseModel, ConfigDict, Field

from helpdesk.dto.action_taken_dto import ActionTaken


class ActionTakenBody(BaseModel):
    """The tool the workflow ran, its label and the outside service's reference for it."""

    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1)
    label: str = Field(min_length=1)
    reference: str = Field(min_length=1)

    def dto(self) -> ActionTaken:
        """The action as the repository takes it."""
        return ActionTaken(self.tool, self.label, self.reference)
