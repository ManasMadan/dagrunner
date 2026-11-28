"""Exponential backoff with jitter, as a pure rule."""

import math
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
        delay_s = _capped_backoff_s(settings, attempt) * (0.5 + 0.5 * self._rand())
        return RetryDecision(retry=True, delay_s=delay_s)


def _capped_backoff_s(settings: RetrySettings, attempt: int) -> float:
    """The delay before the jitter: the initial delay grown by the factor, up to the cap.

    `factor ** n` overflows a float long before a large attempt number is unreasonable to
    configure, so I first work out, as logarithms, how many steps reach the cap and stop there.
    The attempt is only compared with that count, never turned into a float.
    """
    growth = math.log(settings.backoff_factor)
    if growth == 0:
        # A factor of 1 never grows the delay.
        return min(settings.max_delay_s, settings.initial_delay_s)
    steps = attempt - 1
    if steps >= math.log(settings.max_delay_s / settings.initial_delay_s) / growth:
        return settings.max_delay_s
    return min(settings.max_delay_s, settings.initial_delay_s * settings.backoff_factor**steps)
