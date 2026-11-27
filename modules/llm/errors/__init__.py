"""The errors the llm module defines."""

from modules.llm.errors.base_error import LlmError
from modules.llm.errors.invalid_schema_error import InvalidSchema
from modules.llm.errors.llm_not_configured_error import LlmNotConfigured
from modules.llm.errors.unsupported_option_error import UnsupportedOption

__all__ = ["InvalidSchema", "LlmError", "LlmNotConfigured", "UnsupportedOption"]
