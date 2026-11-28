"""The error for rejecting an action while sending the draft written for approving it."""

from helpdesk.errors.base_error import HelpdeskError


class DraftUnchanged(HelpdeskError):
    """The draft tells the customer the action was done, so a reject must not send it as is."""

    type = "draft_unchanged"

    def __init__(self, label: str) -> None:
        """Name the action the draft was written for."""
        super().__init__(f"The draft was written for an approved {label}; edit it or clear it")
