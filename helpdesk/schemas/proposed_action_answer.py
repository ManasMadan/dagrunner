"""The action in a proposal, as the paused run shows it."""

from pydantic import BaseModel

from core.types import JsonObject
from helpdesk.dto.proposed_action_dto import ProposedAction


class ProposedActionAnswer(BaseModel):
    """The tool the assistant suggests, its label and its arguments."""

    tool: str
    label: str
    args: JsonObject

    def dto(self) -> ProposedAction:
        """The action as the helpdesk passes it around."""
        return ProposedAction(self.tool, self.label, self.args)
