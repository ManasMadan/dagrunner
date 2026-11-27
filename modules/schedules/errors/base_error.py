"""The base of the errors the schedules module raises."""

from core.errors import BaseError


class SchedulesError(BaseError):
    """The base of every error the schedules module raises, so a caller can catch them as one."""

    type = "schedules_error"
