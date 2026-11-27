"""Exponential backoff with jitter, as a pure rule."""

from collections.abc import Callable

from core.errors import BaseError
from modules.retry.dto.retry_decision_dto import RetryDecision
from modules.retry.dto.retry_settings_dto import RetrySettings
from modules.retry.errors.invalid_attempt_error import InvalidAttempt


class ExponentialBackoff:
    """Retries a retryable error until the node's attempts are used up.

    The delay grows by the settings' factor with each attempt, is capped, and is then scaled by
    a random factor between 0.5 and 1 so that runs which failed together do not all come back
    at the same moment.
    """

    def __init__(self, rand: Callable[[], float]) -> None:
        """Take the source of randomness, a function returning a float in [0, 1]."""
        self._rand = rand

    def decide(self, settings: RetrySettings, attempt: int, error: BaseError) -> RetryDecision:
        """Decide after attempt number `attempt` (counting from 1) failed with `error`."""
        if attempt < 1:
            raise InvalidAttempt(f"attempt counts from 1, got {attempt}")
        if error.permanent or attempt >= settings.max_attempts:
            return RetryDecision(retry=False, delay_s=0.0)
        backoff_s = settings.initial_delay_s * settings.backoff_factor ** (attempt - 1)
        delay_s = min(settings.max_delay_s, backoff_s) * (0.5 + 0.5 * self._rand())
        return RetryDecision(retry=True, delay_s=delay_s)
