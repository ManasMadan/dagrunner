"""The base of the simulated external service's errors."""

from core.errors import BaseError


class ExternalError(BaseError):
    """An error the simulated external service raises."""

    type = "external_error"
