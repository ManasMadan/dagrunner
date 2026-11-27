"""The base of the errors the runs module raises."""

from core.errors import BaseError


class RunsError(BaseError):
    """The base of every error an operation on runs raises, so a caller can catch them as one."""

    type = "runs_error"
