"""The answer a retry policy gives."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RetryDecision:
    """Whether to try a node again, and how long to wait first (0 when there is no retry)."""

    retry: bool
    delay_s: float
