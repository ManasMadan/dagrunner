"""The base of the errors the workers module raises."""

from core.errors import BaseError


class WorkersError(BaseError):
    """The base of every error the workers module raises, so a caller can catch them as one."""

    type = "workers_error"
