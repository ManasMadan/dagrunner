"""The error a value object raises when it is built with values that contradict each other."""

from core.errors.base_error import BaseError


class InvalidEntity(BaseError):
    """A value was built with fields that cannot all be true at once."""

    type = "invalid_entity"
