"""The platform's defaults for a node's settings."""

from dataclasses import dataclass

from modules.retry import RetrySettings


@dataclass(frozen=True, slots=True)
class NodeDefaults:
    """The platform's defaults, used where neither a node nor the file's defaults say."""

    timeout_s: float
    retry: RetrySettings
