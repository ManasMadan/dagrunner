"""The interface of a retry policy."""

from typing import Protocol

from core.errors import BaseError
from modules.retry.dto.retry_decision_dto import RetryDecision
from modules.retry.dto.retry_settings_dto import RetrySettings


class RetryPolicy(Protocol):
    """Decides whether a failed node is tried again, and after how long."""

    def decide(self, settings: RetrySettings, attempt: int, error: BaseError) -> RetryDecision:
        """Decide after attempt number `attempt` (counting from 1) failed with `error`."""
        ...
