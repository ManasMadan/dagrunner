"""Either pause of the `helpdesk` workflow, told apart by its `kind`."""

from typing import Annotated

from pydantic import Field, RootModel

from helpdesk.dto.proposal_dto import Proposal
from helpdesk.dto.tool_request_dto import ToolRequest
from helpdesk.schemas.proposal_answer import ProposalAnswer
from helpdesk.schemas.tool_request_answer import ToolRequestAnswer


class PauseAnswer(
    RootModel[Annotated[ToolRequestAnswer | ProposalAnswer, Field(discriminator="kind")]]
):
    """The payload a paused run asked with: a tool call to approve, or a reply to send."""

    def dto(self) -> ToolRequest | Proposal:
        """The pause as the helpdesk passes it around."""
        return self.root.dto()
