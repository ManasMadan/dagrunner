"""The tools the LLM may call while it proposes the next step, by name."""

from core.types import JsonObject
from managers.helpdesk.tools.close_ticket import CLOSE_TICKET
from managers.helpdesk.tools.issue_refund import ISSUE_REFUND
from managers.helpdesk.tools.reset_password import RESET_PASSWORD
from managers.helpdesk.tools.tool import Tool

TOOLS: dict[str, Tool] = {tool.name: tool for tool in (ISSUE_REFUND, RESET_PASSWORD, CLOSE_TICKET)}


def tool_specs() -> list[JsonObject]:
    """Describe every tool in the form `bind_tools` takes."""
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.args.model_json_schema(),
            },
        }
        for tool in TOOLS.values()
    ]


__all__ = ["TOOLS", "Tool", "tool_specs"]
