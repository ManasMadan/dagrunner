"""The base of the errors the ticket_triage manager defines."""

from core.errors import BaseError


class TriageError(BaseError):
    """The base of every error the ticket_triage manager defines."""

    type = "triage_error"
