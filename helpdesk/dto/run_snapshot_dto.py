"""What the helpdesk read of a ticket's run."""

from dataclasses import dataclass

from core.types import JsonObject
from helpdesk.dto.proposal_dto import Proposal
from helpdesk.dto.tool_request_dto import ToolRequest


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    """The run's state, the payload its pause asked with if it is waiting (raw, and read as a
    tool request or a reply proposal), and its full detail as `GET /runs/{id}` answered it, for
    the run panel."""

    state: str
    approval_payload: JsonObject | None
    detail: JsonObject
    pause: Proposal | ToolRequest | None = None
