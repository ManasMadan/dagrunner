"""The base of the errors the helpdesk manager defines."""

from core.errors import BaseError


class HelpdeskError(BaseError):
    """The base of every error the helpdesk manager defines."""

    type = "helpdesk_error"
