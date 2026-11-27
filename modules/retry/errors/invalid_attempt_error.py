"""The error the backoff raises for an attempt number it cannot have been given."""

from modules.retry.errors.base_error import RetryError


class InvalidAttempt(RetryError):
    """An attempt number below one: attempts count from 1, so the caller has a bug.

    It is permanent, because asking again with the same number cannot go any better.
    """

    type = "invalid_attempt"
    permanent = True
