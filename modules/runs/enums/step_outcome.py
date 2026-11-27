"""How one run of a node ended."""

from enum import StrEnum


class StepOutcome(StrEnum):
    """How one run of a node ended. A step is a record, not a state."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PAUSED = "paused"
