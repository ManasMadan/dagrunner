"""The error the guarded executor raises for a tool that is not guarded."""

from managers.helpdesk.errors.base_error import HelpdeskError
from modules.retry import PermanentError


class UnguardedTool(HelpdeskError, PermanentError):
    """A tool with no guard was sent to the executor, which runs only guarded tools.

    Only `issue_refund` and `reset_password` have a side effect; anything else reaching the
    executor is a wiring mistake, and a retry cannot fix it.
    """

    type = "unguarded_tool"
    permanent = True

    def __init__(self, name: str) -> None:
        """Name the tool."""
        super().__init__(f"tool {name!r} is not guarded, so the executor will not run it")
