"""The error for a call to dagrunner that did not get through."""

from helpdesk.errors.base_error import HelpdeskError


class PlatformUnavailable(HelpdeskError):
    """dagrunner could not be reached, or answered with an error."""

    type = "platform_unavailable"
