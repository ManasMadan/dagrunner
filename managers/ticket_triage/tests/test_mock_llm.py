import pytest
from langchain_core.messages import HumanMessage
from pydantic import TypeAdapter

from managers.ticket_triage.errors import TriageError, UnknownPrompt
from managers.ticket_triage.mock_llm import triage_responder

JSON_OBJECT = TypeAdapter(dict[str, object])


def prompt(task: str, text: str) -> list[HumanMessage]:
    """Build a prompt in the shape the nodes write: the task, an instruction, then the ticket."""
    return [
        HumanMessage(f"TASK: {task}\nSome instruction naming account and outage.\nTicket:\n{text}")
    ]


@pytest.mark.parametrize(
    ("text", "severity", "category"),
    [
        ("total outage since 9am", "high", "technical"),
        ("possible data breach", "high", "security"),
        ("data loss after the update", "high", "technical"),
        ("refund for a double charge", "low", "billing"),
        ("I cannot reset my password", "low", "account"),
        ("do you have a dark mode", "low", "other"),
    ],
)
def test_the_mock_rules(text: str, severity: str, category: str) -> None:
    """The keyword rules read only the ticket, never the instruction above it."""
    answer = JSON_OBJECT.validate_json(triage_responder(prompt("classify", text)))
    assert answer == {"category": category, "severity": severity}


def test_the_reply_is_the_template_for_the_tickets_category() -> None:
    """A reply prompt gets a fixed text per category, the same on every call."""
    billing = triage_responder(prompt("reply", "refund for a double charge"))
    assert billing == triage_responder(prompt("reply", "where is my invoice"))
    assert billing != triage_responder(prompt("reply", "do you have a dark mode"))
    assert "billing" in billing


def test_only_the_first_message_is_read() -> None:
    """A re-ask adds a message naming the error; the rules still see only the ticket."""
    messages = [*prompt("classify", "do you have a dark mode"), HumanMessage("error: bug")]
    assert JSON_OBJECT.validate_json(triage_responder(messages))["category"] == "other"


@pytest.mark.parametrize(
    "text",
    ["TASK: summarise\nTicket:\nhello", "TASK: classify\nno ticket here", "hello"],
)
def test_a_prompt_it_does_not_know_is_refused(text: str) -> None:
    """An unknown task, or a prompt with no ticket in it, raises instead of guessing."""
    with pytest.raises(UnknownPrompt) as caught:
        triage_responder([HumanMessage(text)])
    assert isinstance(caught.value, TriageError)
    assert caught.value.permanent
