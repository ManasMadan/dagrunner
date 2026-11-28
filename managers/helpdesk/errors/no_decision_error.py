"""The error act raises when it runs with no decision to carry out."""

from managers.helpdesk.errors.base_error import HelpdeskError
from modules.retry import PermanentError


class NoDecision(HelpdeskError, PermanentError):
    """act ran without a decision, which the graph's edges never allow; a retry cannot help."""

    type = "no_decision"
    permanent = True

    def __init__(self) -> None:
        """Say what was missing."""
        super().__init__("act ran with no decision to carry out")
