from collections.abc import Iterator
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, Generation, LLMResult
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from pydantic import BaseModel, TypeAdapter

from core.logging import bind_context, clear_context
from modules.llm.services.mock_chat_model import MockChatModel
from modules.llm.services.usage_logger import UsageLogger
from modules.telemetry import Metrics
from tests.support.telemetry import attrs, sums

JSON_OBJECT = TypeAdapter(dict[str, object])


class Answer(BaseModel):
    """A one-field schema for a structured call."""

    a: int


@pytest.fixture(autouse=True)
def no_bound_context() -> Iterator[None]:
    """Start and end each test with no run bound to the log context."""
    clear_context()
    yield
    clear_context()


def usage_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    """Return the `llm_usage` lines written to stdout so far."""
    lines = [JSON_OBJECT.validate_json(line) for line in capsys.readouterr().out.splitlines()]
    return [line for line in lines if line["event"] == "llm_usage"]


def test_one_usage_line_per_call(capsys: pytest.CaptureFixture[str], metrics: Metrics) -> None:
    bind_context(run_id="r1", node="classify")
    model = MockChatModel(responder=lambda _: "three words here", callbacks=[UsageLogger(metrics)])
    model.invoke("hi there")
    model.invoke("again")
    first, second = usage_lines(capsys)
    assert (first["model"], first["input_tokens"], first["output_tokens"]) == ("mock", 2, 3)
    assert (first["run_id"], first["node"]) == ("r1", "classify")
    assert second["input_tokens"] == 1


def test_a_structured_call_is_logged_once(
    capsys: pytest.CaptureFixture[str], metrics: Metrics
) -> None:
    model = MockChatModel(responder=lambda _: '{"a": 1}', callbacks=[UsageLogger(metrics)])
    model.with_structured_output(Answer).invoke("hi")
    assert len(usage_lines(capsys)) == 1


def test_a_reply_without_usage_writes_no_line(
    capsys: pytest.CaptureFixture[str], metrics: Metrics
) -> None:
    UsageLogger(metrics).on_llm_end(
        LLMResult(generations=[[Generation(text="hi")]]), run_id=uuid4()
    )
    assert usage_lines(capsys) == []


def test_a_provider_reply_is_logged_with_its_model_name(
    capsys: pytest.CaptureFixture[str], metrics: Metrics
) -> None:
    message = AIMessage(
        "hi",
        usage_metadata={"input_tokens": 12, "output_tokens": 4, "total_tokens": 16},
        response_metadata={"model_name": "claude-fable-5-2"},
    )
    UsageLogger(metrics).on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=uuid4()
    )
    (line,) = usage_lines(capsys)
    assert (line["model"], line["input_tokens"], line["output_tokens"]) == (
        "claude-fable-5-2",
        12,
        4,
    )


def test_a_reply_without_a_model_name_is_logged_as_unknown(
    capsys: pytest.CaptureFixture[str], metrics: Metrics
) -> None:
    message = AIMessage(
        "hi", usage_metadata={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
    )
    UsageLogger(metrics).on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=uuid4()
    )
    (line,) = usage_lines(capsys)
    assert line["model"] == "unknown"


def test_an_llm_call_counts_calls_and_tokens(
    metrics: Metrics, reader: InMemoryMetricReader
) -> None:
    """Each call counts once by model, and its tokens count by model and direction."""
    model = MockChatModel(responder=lambda _: "three words here", callbacks=[UsageLogger(metrics)])
    model.invoke("hi there")
    model.invoke("again")
    found = sums(reader)
    assert found["dagrunner.llm.calls"] == {attrs(model="mock"): 2}
    assert found["dagrunner.llm.tokens"] == {
        attrs(model="mock", direction="input"): 3,
        attrs(model="mock", direction="output"): 6,
    }
