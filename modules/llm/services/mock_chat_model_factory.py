"""Builds the mock chat model, with usage logging attached."""

from langchain_core.language_models import BaseChatModel

from modules.llm.services.mock_chat_model import MockChatModel, Responder
from modules.llm.services.usage_logger import UsageLogger
from modules.telemetry import Metrics


class MockChatModelFactory:
    """Builds the mock model around a manager's responder."""

    def __init__(self, responder: Responder, delay_s: float, metrics: Metrics) -> None:
        """Keep the responder, the delay each call waits for, and where usage is counted."""
        self._responder = responder
        self._delay_s = delay_s
        self._metrics = metrics

    def create(self) -> BaseChatModel:
        """Return a mock model that logs its usage."""
        return MockChatModel(
            responder=self._responder,
            delay_s=self._delay_s,
            callbacks=[UsageLogger(self._metrics)],
        )
