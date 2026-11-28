"""A tool call a ticket's paused run waits on the admin to approve or reject."""

from dataclasses import dataclass

from core.types import JsonObject
from helpdesk.dto.proposed_action_dto import ProposedAction


@dataclass(frozen=True, slots=True)
class ToolRequest:
    """The tool pause's payload: the turn it is for, how many customer messages it was made
    from, the ticket's classification and the action the assistant wants to run."""

    turn: int
    customer_messages: int
    classification: JsonObject
    action: ProposedAction
