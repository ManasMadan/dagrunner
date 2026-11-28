"""The password reset tool."""

from managers.helpdesk.tools.tool import Tool
from managers.helpdesk.tools.tool_args import ToolArgs

RESET_PASSWORD = Tool(
    name="reset_password",
    label="password reset",
    description="Send the customer a password reset link, once an admin approves it.",
    args=ToolArgs,
    external=True,
)
