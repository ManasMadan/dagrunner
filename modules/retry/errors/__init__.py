"""The errors the retry module defines."""

from modules.retry.errors.base_error import RetryError
from modules.retry.errors.permanent_error import PermanentError

__all__ = ["PermanentError", "RetryError"]
