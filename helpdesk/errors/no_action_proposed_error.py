"""The error for approving or rejecting an action nobody proposed."""

from helpdesk.errors.base_error import HelpdeskError


class NoActionProposed(HelpdeskError):
    """The proposal has no action, so there is nothing to approve or reject."""

    type = "no_action_proposed"

    def __init__(self) -> None:
        """Say why."""
        super().__init__("The assistant proposed no action to approve or reject")
