"""The base of the errors the retry module defines."""

from core.errors import BaseError


class RetryError(BaseError):
    """The base of every error the retry module defines, so a caller can catch them as one."""

    type = "retry_error"
