"""The error classify raises when the LLM's answer still does not fit after one more ask."""

from managers.ticket_triage.errors.base_error import TriageError
from modules.retry import PermanentError


class UnusableClassification(TriageError, PermanentError):
    """The LLM gave two classifications that did not fit; asking a third time would not help.

    It is a `PermanentError` too, so the run fails at once instead of retrying the node.
    """

    type = "unusable_classification"
    permanent = True

    def __init__(self, reason: str) -> None:
        """Name why the second answer did not fit."""
        super().__init__(f"the LLM's classification did not fit twice: {reason}")
