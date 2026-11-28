"""The error the tool node raises when it runs with no tool call to carry out."""

from managers.helpdesk.errors.base_error import HelpdeskError
from modules.retry import PermanentError


class NoToolCall(HelpdeskError, PermanentError):
    """The tool node ran without a tool call, which the graph's edges never allow; a retry
    cannot help."""

    type = "no_tool_call"
    permanent = True

    def __init__(self) -> None:
        """Say what was missing."""
        super().__init__("the tool node ran with no tool call to carry out")
