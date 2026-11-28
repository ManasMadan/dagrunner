from collections.abc import Sequence
from typing import Literal

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolCall
from langchain_core.runnables import RunnableBinding
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, ValidationError

from modules.llm import InvalidSchema, UnsupportedOption
from modules.llm.services.mock_chat_model import MockChatModel


class Classification(BaseModel):
    """A schema shaped like the one the triage manager asks for."""

    category: Literal["billing", "technical", "account", "security", "other"]
    severity: Literal["low", "high"]


def test_the_mock_answers_from_its_responder_and_reports_usage() -> None:
    reply = MockChatModel(responder=lambda messages: "hello there").invoke("hi")
    assert reply.content == "hello there"
    assert reply.usage_metadata == {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3}
    assert reply.response_metadata["model_name"] == "mock"


def test_the_responder_sees_every_message() -> None:
    seen: list[str] = []

    def responder(messages: Sequence[BaseMessage]) -> str:
        seen.extend(message.text for message in messages)
        return "ok"

    reply = MockChatModel(responder=responder).invoke(
        [SystemMessage("TASK: classify"), HumanMessage("my invoice is wrong")]
    )
    assert seen == ["TASK: classify", "my invoice is wrong"]
    assert reply.usage_metadata is not None
    assert reply.usage_metadata["input_tokens"] == 6


def test_structured_output_is_parsed_into_the_schema() -> None:
    model = MockChatModel(responder=lambda _: '{"category": "billing", "severity": "low"}')
    result = model.with_structured_output(Classification).invoke("my invoice is wrong")
    assert result == Classification(category="billing", severity="low")


def test_structured_output_that_does_not_fit_raises_a_validation_error() -> None:
    model = MockChatModel(responder=lambda _: '{"category": "weather", "severity": "low"}')
    with pytest.raises(ValidationError):
        model.with_structured_output(Classification).invoke("hi")


def test_structured_output_that_is_not_json_raises_an_output_parser_exception() -> None:
    model = MockChatModel(responder=lambda _: "billing, low")
    with pytest.raises(OutputParserException):
        model.with_structured_output(Classification).invoke("hi")


def test_structured_output_options_the_mock_does_not_cover_are_refused() -> None:
    model = MockChatModel(responder=lambda _: "{}")
    with pytest.raises(UnsupportedOption, match="include_raw") as raw:
        model.with_structured_output(Classification, include_raw=True)
    assert (raw.value.options, raw.value.type, raw.value.permanent) == (
        ("include_raw",),
        "unsupported_option",
        True,
    )
    with pytest.raises(UnsupportedOption, match="method") as method:
        model.with_structured_output(Classification, method="json_schema")
    assert method.value.options == ("method",)


def test_structured_output_takes_only_a_pydantic_schema() -> None:
    model = MockChatModel(responder=lambda _: "{}")
    with pytest.raises(InvalidSchema, match="pydantic") as caught:
        model.with_structured_output({"type": "object"})
    assert (caught.value.type, caught.value.permanent) == ("invalid_schema", True)


def test_the_mock_waits_for_its_delay() -> None:
    waits: list[float] = []
    MockChatModel(responder=lambda _: "ok", delay_s=2.5, sleep=waits.append).invoke("hi")
    assert waits == [2.5]


def test_the_mock_does_not_sleep_without_a_delay() -> None:
    waits: list[float] = []
    MockChatModel(responder=lambda _: "ok", sleep=waits.append).invoke("hi")
    assert waits == []


class Lookup(BaseModel):
    """A tool's arguments, as a manager declares them."""

    query: str


def test_a_responder_can_answer_with_tool_calls() -> None:
    """An `AIMessage` from the responder keeps its tool calls, with word-count usage."""
    call: ToolCall = {"name": "lookup", "args": {"query": "refund"}, "id": "call-1"}
    model = MockChatModel(responder=lambda _: AIMessage("let me check", tool_calls=[call]))
    reply = model.bind_tools([Lookup]).invoke("hi there")
    assert isinstance(reply, AIMessage)
    assert reply.content == "let me check"
    assert [(c["name"], c["args"]) for c in reply.tool_calls] == [("lookup", {"query": "refund"})]
    assert reply.usage_metadata == {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5}


def test_bind_tools_binds_the_tools_in_openai_form() -> None:
    """The tools are converted as a real model's `bind_tools` would, and the responder ignores
    them."""
    model = MockChatModel(responder=lambda _: "ok")
    bound = model.bind_tools([Lookup])
    assert isinstance(bound, RunnableBinding)
    assert bound.kwargs["tools"] == [convert_to_openai_tool(Lookup)]
    assert bound.invoke("hi").content == "ok"


def test_bind_tools_options_the_mock_does_not_cover_are_refused() -> None:
    """A tool choice or any other option raises, as with structured output."""
    model = MockChatModel(responder=lambda _: "ok")
    with pytest.raises(UnsupportedOption, match="tool_choice"):
        model.bind_tools([Lookup], tool_choice="any")
    with pytest.raises(UnsupportedOption, match="parallel_tool_calls") as caught:
        model.bind_tools([Lookup], parallel_tool_calls=False)
    assert caught.value.options == ("parallel_tool_calls",)
