"""Builds the mock chat model, with usage logging attached."""

from langchain_core.language_models import BaseChatModel

from modules.llm.services.mock_chat_model import MockChatModel, Responder
from modules.llm.services.usage_logger import UsageLogger


class MockChatModelFactory:
    """Builds the mock model around a manager's responder."""

    def __init__(self, responder: Responder, delay_s: float) -> None:
        """Keep the responder and the delay each call waits for."""
        self._responder = responder
        self._delay_s = delay_s

    def create(self) -> BaseChatModel:
        """Return a mock model that logs its usage."""
        return MockChatModel(
            responder=self._responder, delay_s=self._delay_s, callbacks=[UsageLogger()]
        )
