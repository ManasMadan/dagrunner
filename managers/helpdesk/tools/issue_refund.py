"""The refund tool."""

from managers.helpdesk.tools.tool import Tool
from managers.helpdesk.tools.tool_args import ToolArgs


class IssueRefundArgs(ToolArgs):
    """A refund: why, and how much when the customer said."""

    amount_usd: float | None = None


ISSUE_REFUND = Tool(
    name="issue_refund",
    label="refund",
    description="Refund the customer for a charge, once an admin approves it.",
    args=IssueRefundArgs,
    external=True,
)
