"""How often a node is tried and how long the platform waits between tries."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RetrySettings:
    """How often a node is tried and how long the platform waits between tries."""

    max_attempts: int
    initial_delay_s: float
    backoff_factor: float
    max_delay_s: float
