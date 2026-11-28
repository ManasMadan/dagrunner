"""The tool the LLM calls to suggest closing the ticket."""

from managers.helpdesk.tools.tool import Tool
from managers.helpdesk.tools.tool_args import ToolArgs

CLOSE_TICKET = Tool(
    name="close_ticket",
    label="close",
    description="Suggest closing the ticket because the customer's problem looks solved.",
    args=ToolArgs,
    external=False,
)
