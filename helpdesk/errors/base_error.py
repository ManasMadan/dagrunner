"""The base of the helpdesk's errors."""

from core.errors import BaseError


class HelpdeskError(BaseError):
    """An error the helpdesk raises."""

    type = "helpdesk_error"
