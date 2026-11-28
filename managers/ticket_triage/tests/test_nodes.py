from collections.abc import Sequence

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage
from pydantic import TypeAdapter, ValidationError

from managers.ticket_triage.errors import UnusableClassification
from managers.ticket_triage.graph import build
from managers.ticket_triage.nodes import classify_ticket
from managers.ticket_triage.prompts import CLASSIFY_INSTRUCTION
from managers.ticket_triage.schemas import TicketDict
from managers.ticket_triage.tests.support import (
    INVOICE,
    RUN,
    Crashed,
    ExternalService,
    Prompts,
    binding,
    compiled,
    thread,
)
from modules.graph.services.local_runner import run_locally
from modules.graph.services.run_context import FAULT_EXIT_CODE
from modules.graph.services.segment_bound import segment_bound
from modules.llm.services.mock_chat_model import MockChatModel
from modules.retry import DefaultErrorClassifier, PermanentError

STATE = TypeAdapter(dict[str, object])
TICKET: TicketDict = {"subject": "Help", "description": "total outage since 9am"}
GOOD = '{"category": "technical", "severity": "high"}'


class Scripted:
    """A responder that gives its answers in order and keeps every prompt it was sent."""

    def __init__(self, *answers: str) -> None:
        """Keep the answers to give, one per call."""
        self.answers = list(answers)
        self.prompts: list[list[str]] = []

    def __call__(self, messages: Sequence[BaseMessage]) -> str:
        """Record the prompt and give the next answer."""
        self.prompts.append([message.text for message in messages])
        return self.answers.pop(0)


@pytest.mark.parametrize("bad", ["not json at all", '{"category": "weather", "severity": "low"}'])
def test_a_bad_classification_is_asked_for_once_more(bad: str) -> None:
    """Text that is not JSON, or JSON that does not fit, gets one more ask with the error."""
    responder = Scripted(bad, GOOD)
    answer = classify_ticket(MockChatModel(responder=responder), TICKET)
    assert answer == {"category": "technical", "severity": "high"}
    assert len(responder.prompts) == 2
    first, second = responder.prompts
    assert first[0].startswith(f"{CLASSIFY_INSTRUCTION}\nTicket:\n")
    assert second[:2] == [first[0], bad]
    assert len(second) == 3
    assert "did not fit" in second[-1]


def test_an_empty_answer_is_not_shown_back() -> None:
    """With no text to show, the re-ask carries only the error."""
    responder = Scripted("", GOOD)
    classify_ticket(MockChatModel(responder=responder), TICKET)
    first, second = responder.prompts
    assert second[0] == first[0]
    assert len(second) == 2
    assert "did not fit" in second[-1]


def test_a_call_that_failed_before_any_reply_is_asked_again_without_one() -> None:
    """A call can fail inside the model, so no reply text was seen: the re-ask carries the error.

    A real model's own parsing can fail this way; the mock does when its responder raises.
    """

    def fail_first(messages: Sequence[BaseMessage]) -> str:
        """Fail the first call before answering, then answer the second like `Scripted`."""
        if not responder.prompts:
            responder.prompts.append([message.text for message in messages])
            raise OutputParserException("the reply could not be read")
        return responder(messages)

    responder = Scripted(GOOD)
    answer = classify_ticket(MockChatModel(responder=fail_first), TICKET)
    assert answer == {"category": "technical", "severity": "high"}
    first, second = responder.prompts
    assert second[0] == first[0]
    assert len(second) == 2
    assert "could not be read" in second[-1]


def test_a_classification_that_stays_bad_is_a_permanent_error() -> None:
    """A second bad answer fails the node for good, after exactly two calls."""
    responder = Scripted("nope", '{"category": "billing"}')
    with pytest.raises(UnusableClassification) as caught:
        classify_ticket(MockChatModel(responder=responder), TICKET)
    assert isinstance(caught.value, PermanentError)
    assert caught.value.permanent
    assert len(responder.prompts) == 2


def test_a_ticket_without_a_description_is_refused() -> None:
    """The run's input is checked at classify, before the LLM is asked anything."""
    with pytest.raises(ValidationError):
        run_locally(build, {"ticket": {"subject": "Help"}}, None)


def test_send_posts_with_the_runs_stable_key_and_a_retry_is_deduped(
    external: ExternalService,
) -> None:
    """A crash after the service took the call is retried with the same key: one delivery.

    This is the window of spec section 15: the service has the delivery, the task's result is
    not saved yet, and the next attempt posts again and gets the first answer back.
    """
    final = crash_after_send_then_resume()
    [first] = external.deliveries()
    assert first["key"] == f"{RUN}:send"
    assert final["delivery"] == answer_of(first)


def test_with_dedupe_off_the_retry_delivers_twice(external: ExternalService) -> None:
    """The remaining window of spec section 15: a receiver that does not dedupe stores two."""
    httpx.post(f"{external.url}/admin/faults", json={"dedupe": False}).raise_for_status()
    final = crash_after_send_then_resume()
    first, second = external.deliveries()
    assert first["key"] == second["key"] == f"{RUN}:send"
    assert first["delivery_id"] != second["delivery_id"]
    assert final["delivery"] == answer_of(second)


def test_a_refused_send_raises_the_http_error(external: ExternalService) -> None:
    """A 503 from the service fails the node with httpx's error, which the classifier retries."""
    httpx.post(f"{external.url}/admin/faults", json={"fail_next": 1}).raise_for_status()
    with pytest.raises(httpx.HTTPStatusError) as caught:
        run_locally(build, INVOICE, None)
    assert caught.value.response.status_code == 503
    assert external.deliveries() == []


def test_a_slow_service_times_out_and_the_send_is_retried(
    external: ExternalService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A service slower than `EXTERNAL_TIMEOUT_S` fails the send with a retryable timeout.

    The next attempt posts again with the same key and the run ends with one delivery.
    """
    monkeypatch.setenv("EXTERNAL_TIMEOUT_S", "0.2")
    faults = {"delay_next": 1, "delay_s": 1.0}
    httpx.post(f"{external.url}/admin/faults", json=faults).raise_for_status()
    graph, config = compiled(build), thread()
    with segment_bound(binding()), pytest.raises(httpx.TimeoutException) as caught:
        graph.invoke(INVOICE, config)
    assert DefaultErrorClassifier().classify(caught.value, node="send").permanent is False
    with segment_bound(binding(node_attempts={"send": 1})):
        final = STATE.validate_python(graph.invoke(None, config))
    [stored] = external.deliveries()
    assert final["delivery"] == answer_of(stored)


def test_a_crash_after_the_draft_resumes_without_classifying_again(
    external: ExternalService,
) -> None:
    """The draft's fault point sits after the LLM call and before anything leaves.

    The next attempt starts at draft: classify finished before the crash, so its LLM call is
    not made again, and the run goes on to send.
    """
    graph, prompts = compiled(build), Prompts()
    config = thread(prompts)
    crashing = binding(faults=frozenset({"ticket_triage.draft:after_llm@1"}))
    with segment_bound(crashing), pytest.raises(Crashed):
        graph.invoke(INVOICE, config)
    assert external.deliveries() == []
    with segment_bound(binding(node_attempts={"draft": 1})):
        final = STATE.validate_python(graph.invoke(None, config))
    assert prompts.first_lines.count(CLASSIFY_INSTRUCTION) == 1
    assert len(external.deliveries()) == 1
    assert "delivery" in final


def crash_after_send_then_resume() -> dict[str, object]:
    """Run a low ticket, crash at send's fault point, resume as attempt 2; return the end state."""
    graph, config = compiled(build), thread()
    crashing = binding(faults=frozenset({"ticket_triage.send:after_send@1"}))
    with segment_bound(crashing), pytest.raises(Crashed) as caught:
        graph.invoke(INVOICE, config)
    assert caught.value.args == (FAULT_EXIT_CODE,)
    with segment_bound(binding(node_attempts={"send": 1})):
        return STATE.validate_python(graph.invoke(None, config))


def answer_of(stored: dict[str, object]) -> dict[str, object]:
    """The answer the service gave for a stored delivery: everything but the body."""
    return {key: stored[key] for key in ("delivery_id", "key", "received_at")}
