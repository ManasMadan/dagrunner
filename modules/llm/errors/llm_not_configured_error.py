"""The error raised when real mode is asked for without a model to call."""

from modules.llm.errors.base_error import LlmError


class LlmNotConfigured(LlmError):
    """Real LLM mode was asked for without a model; no retry can fix a missing setting."""

    type = "llm_not_configured"
    permanent = True

    def __init__(self, message: str = "real LLM mode needs LLM_MODEL, as provider:model") -> None:
        """Keep the message, which by default names the setting to fill in."""
        super().__init__(message)
