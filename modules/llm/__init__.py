"""Chat models for managers: a mock that needs no API key, a real provider, and usage logging.

Only the errors are re-exported here. Everything else names LangChain's `BaseChatModel`, so
importing it would load LangChain; callers import those files by path.
"""

from modules.llm.errors import InvalidSchema, LlmError, LlmNotConfigured, UnsupportedOption

__all__ = ["InvalidSchema", "LlmError", "LlmNotConfigured", "UnsupportedOption"]
