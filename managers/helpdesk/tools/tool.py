"""A tool the LLM may call while it proposes the next step."""

from dataclasses import dataclass

from managers.helpdesk.tools.tool_args import ToolArgs


@dataclass(frozen=True, slots=True)
class Tool:
    """A tool: its name for the model, the noun its buttons use, and what it takes.

    The buttons say "Approve {label}" and "Reject {label}", so their text comes from here and
    never from the model. A `guarded` tool has a side effect at the external service and runs
    only through `execute_guarded`, which pauses for an admin's approval first; `close_ticket`
    is not guarded, as it does nothing but let the model suggest closing.
    """

    name: str
    label: str
    description: str
    args: type[ToolArgs]
    guarded: bool
