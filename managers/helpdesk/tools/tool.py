"""A tool the LLM may call while it proposes the next step."""

from dataclasses import dataclass

from managers.helpdesk.tools.tool_args import ToolArgs


@dataclass(frozen=True, slots=True)
class Tool:
    """A tool: its name for the model, the noun its buttons use, and what it takes.

    The buttons say "Approve {label}" and "Reject {label}", so their text comes from here and
    never from the model. `external` says whether approving it calls the external service;
    `close_ticket` does not, as it is only the model's way to suggest closing.
    """

    name: str
    label: str
    description: str
    args: type[ToolArgs]
    external: bool
