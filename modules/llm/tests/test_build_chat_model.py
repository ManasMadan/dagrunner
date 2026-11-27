from collections.abc import Sequence

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import BaseMessage

from modules.llm import LlmNotConfigured
from modules.llm.services.build_chat_model import build_chat_model
from modules.llm.services.mock_chat_model import MockChatModel
from modules.llm.services.usage_logger import UsageLogger


def responder(messages: Sequence[BaseMessage]) -> str:
    """Answer every prompt the same way."""
    return "ok"


def test_mock_mode_builds_the_mock_with_its_delay_and_the_usage_logger() -> None:
    model = build_chat_model("mock", "", responder, 1.5)
    assert isinstance(model, MockChatModel)
    assert (model.responder, model.delay_s) == (responder, 1.5)
    assert isinstance(model.callbacks, list)
    assert [type(callback) for callback in model.callbacks] == [UsageLogger]


def test_real_mode_asks_langchain_for_the_configured_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Building the client makes no request, so a placeholder key is enough and nothing is called.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    model = build_chat_model("real", "anthropic:claude-fable-5-2", responder, 0.0)
    assert isinstance(model, ChatAnthropic)
    assert model.model == "claude-fable-5-2"
    assert isinstance(model.callbacks, list)
    assert [type(callback) for callback in model.callbacks] == [UsageLogger]


def test_real_mode_with_no_model_is_refused() -> None:
    with pytest.raises(LlmNotConfigured, match="LLM_MODEL") as caught:
        build_chat_model("real", "", responder, 0.0)
    assert (caught.value.type, caught.value.permanent) == ("llm_not_configured", True)
