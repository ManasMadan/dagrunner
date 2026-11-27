"""Build the chat model a manager uses, mock or real."""

from typing import Literal

from langchain_core.language_models import BaseChatModel

from modules.llm.protocols.chat_model_factory_protocol import ChatModelFactory
from modules.llm.services.mock_chat_model import Responder
from modules.llm.services.mock_chat_model_factory import MockChatModelFactory
from modules.llm.services.real_chat_model_factory import RealChatModelFactory
from modules.telemetry.services.build_metrics import build_metrics


def build_chat_model(
    mode: Literal["mock", "real"], model: str, responder: Responder, delay_s: float
) -> BaseChatModel:
    """Build the chat model for the configured mode; both kinds log and count their usage.

    The usage is counted on the process's meter provider, which the segment app sets up.
    """
    metrics = build_metrics()
    factory: ChatModelFactory = (
        MockChatModelFactory(responder, delay_s, metrics)
        if mode == "mock"
        else RealChatModelFactory(model, metrics)
    )
    return factory.create()
