"""The error for a click whose form fields the helpdesk cannot take."""

from helpdesk.errors.base_error import HelpdeskError


class InvalidForm(HelpdeskError):
    """A field of the admin's form is missing, empty or too long."""

    type = "invalid_form"
