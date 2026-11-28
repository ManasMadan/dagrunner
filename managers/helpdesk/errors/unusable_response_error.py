"""The error a pause raises when the admin's response is not a shape it reads."""

from managers.helpdesk.errors.base_error import HelpdeskError
from modules.retry import PermanentError


class UnusableResponse(HelpdeskError, PermanentError):
    """The approval came with a response the pause cannot read; a retry would read the same one.

    It is a `PermanentError` too, so the run fails at once instead of retrying the node.
    """

    type = "unusable_response"
    permanent = True

    def __init__(self, reason: str) -> None:
        """Name what was wrong with the response."""
        super().__init__(f"the approval's response is not one this pause reads: {reason}")
