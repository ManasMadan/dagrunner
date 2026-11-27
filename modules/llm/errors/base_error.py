"""The base of the errors the llm module defines."""

from core.errors import BaseError


class LlmError(BaseError):
    """The base of every error the llm module defines, so a caller can catch them as one."""

    type = "llm_error"
