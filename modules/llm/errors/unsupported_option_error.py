"""The error the mock model raises for a structured-output option it does not cover."""

from modules.llm.errors.base_error import LlmError


class UnsupportedOption(LlmError):
    """The mock was asked for `include_raw`, a `method` or another option it would only ignore.

    Raising is better than ignoring the option, since a caller relying on it would then get
    something other than what it asked for, and only from the mock.
    """

    type = "unsupported_option"
    permanent = True
    options: tuple[str, ...]

    def __init__(self, options: tuple[str, ...]) -> None:
        """Keep the options and name them in the message."""
        self.options = options
        super().__init__(f"the mock model does not cover {', '.join(options)}")
