"""The error workflow code raises when no retry could help."""

from modules.retry.errors.base_error import RetryError


class PermanentError(RetryError):
    """Raised on purpose by workflow code when retrying the node cannot help.

    It is permanent by default, and so is any subclass of it, so the run fails at once
    instead of waiting out its attempts.
    """

    type = "permanent_error"
    permanent = True
