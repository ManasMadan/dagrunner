"""The error the mock model raises for a structured-output schema it cannot parse into."""

from modules.llm.errors.base_error import LlmError


class InvalidSchema(LlmError):
    """The mock's structured output was given something other than a pydantic model class."""

    type = "invalid_schema"
    permanent = True

    def __init__(
        self, message: str = "the mock model's structured output takes a pydantic model class"
    ) -> None:
        """Keep the message, which by default says what the mock takes."""
        super().__init__(message)
