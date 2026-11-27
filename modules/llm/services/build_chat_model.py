"""Build the chat model a manager uses, mock or real."""

from typing import Literal

from langchain_core.language_models import BaseChatModel

from modules.llm.protocols.chat_model_factory_protocol import ChatModelFactory
from modules.llm.services.mock_chat_model import Responder
from modules.llm.services.mock_chat_model_factory import MockChatModelFactory
from modules.llm.services.real_chat_model_factory import RealChatModelFactory


def build_chat_model(
    mode: Literal["mock", "real"], model: str, responder: Responder, delay_s: float
) -> BaseChatModel:
    """Build the chat model for the configured mode; both kinds log their usage."""
    factory: ChatModelFactory = (
        MockChatModelFactory(responder, delay_s) if mode == "mock" else RealChatModelFactory(model)
    )
    return factory.create()
