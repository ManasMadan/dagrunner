"""The `helpdesk` workflow's tool pause payload, as the paused run shows it."""

from typing import Literal

from pydantic import BaseModel

from core.types import JsonObject
from helpdesk.dto.proposed_action_dto import ProposedAction
from helpdesk.dto.tool_request_dto import ToolRequest


class ToolRequestAnswer(BaseModel):
    """What the guarded tool asked with: the turn, the classification, the tool, its label and
    the arguments the assistant chose."""

    kind: Literal["tool"]
    turn: int
    customer_messages: int
    classification: JsonObject
    tool: str
    label: str
    args: JsonObject

    def dto(self) -> ToolRequest:
        """The tool request as the helpdesk passes it around."""
        return ToolRequest(
            turn=self.turn,
            customer_messages=self.customer_messages,
            classification=self.classification,
            action=ProposedAction(self.tool, self.label, self.args),
        )
