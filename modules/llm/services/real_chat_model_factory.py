"""Builds a provider's chat model through LangChain, with usage logging attached."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from modules.llm.errors import LlmNotConfigured
from modules.llm.services.usage_logger import UsageLogger
from modules.telemetry import Metrics


class RealChatModelFactory:
    """Builds a provider's model through LangChain's `init_chat_model`."""

    def __init__(self, model: str, metrics: Metrics) -> None:
        """Keep the model ID, written as `provider:model`, and where usage is counted."""
        self._model = model
        self._metrics = metrics

    def create(self) -> BaseChatModel:
        """Return the provider's model with usage logging; this makes no request yet."""
        if not self._model:
            # Settings already refuse this; the check is here for a caller that skips them.
            raise LlmNotConfigured
        return init_chat_model(self._model, callbacks=[UsageLogger(self._metrics)])
