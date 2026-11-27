"""The base of the errors the dispatch module raises."""

from core.errors import BaseError


class DispatchError(BaseError):
    """The base of every error the dispatch module raises, so a caller can catch them as one."""

    type = "dispatch_error"
