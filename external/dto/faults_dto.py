"""The fault switches as they stand."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Faults:
    """The fault switches as they stand. They live in memory, so a restart resets them."""

    fail_next: int = 0
    status: int = 503
    delay_next: int = 0
    delay_s: float = 0.0
    dedupe: bool = True
