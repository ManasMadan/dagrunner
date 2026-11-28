import json
import re

import pytest
from langchain_core.messages import HumanMessage

from managers.helpdesk.errors import UnknownPrompt
from managers.helpdesk.mock_llm import (
    ANSWER_FOOTER,
    FAQ_KEYWORDS,
    NO_ANSWER,
    acknowledgement,
    answer_from_faq,
    classify_ticket_text,
    helpdesk_responder,
)
from managers.helpdesk.prompts import (
    ACKNOWLEDGE_INSTRUCTION,
    ANSWER_INSTRUCTION,
    CLASSIFY_INSTRUCTION,
    DRAFT_INSTRUCTION,
    classified_prompt,
    faq,
    ticket_text,
)
from managers.helpdesk.schemas import TicketDict

TICKET: TicketDict = {
    "id": "T-1001",
    "customer": "ana",
    "subject": "Refund",
    "description": "I was charged twice for November.",
}


def articles() -> dict[str, str]:
    """Read the FAQ's questions and answers."""
    return dict(re.findall(r"^## (.+)\n(.+)$", faq(), re.MULTILINE))


@pytest.mark.parametrize(
    ("subject", "description", "category", "severity"),
    [
        # The sample tickets the helpdesk's submit form offers.
        (
            "How do I export my data?",
            "I need all my projects as CSV for our audit.",
            "platform",
            "low",
        ),
        ("Refund", "I was charged twice for November.", "billing", "low"),
        ("Site is down", "Every page returns a 500 error since 9am.", "technical", "high"),
        (
            "Possible account breach",
            "I got a login alert from a country I've never been to.",
            "security",
            "high",
        ),
        ("Where do I get an API key?", "Want to connect our CI.", "platform", "low"),
        # A question that names another category's word is that category, not platform.
        ("How do I get a refund?", "Wrong plan.", "billing", "low"),
        ("Can I sign in twice", "Two laptops.", "account", "low"),
        ("Export crashes", "The export shows an error.", "technical", "medium"),
        ("Hello", "Just saying hi.", "other", "low"),
    ],
)
def test_the_keyword_rules_classify_the_sample_tickets(
    subject: str, description: str, category: str, severity: str
) -> None:
    """Each sample lands where the helpdesk's demo expects it."""
    assert classify_ticket_text(subject, description) == {
        "category": category,
        "severity": severity,
    }


def test_words_match_whole() -> None:
    """ "blocked" is not "locked" and "however" does not start a question."""
    assert classify_ticket_text("However", "we are blocked") == {
        "category": "other",
        "severity": "low",
    }


def test_every_help_article_has_keywords() -> None:
    """The mock can reach every article in the FAQ, and only those."""
    assert set(articles()) == set(FAQ_KEYWORDS)


@pytest.mark.parametrize("question", list(FAQ_KEYWORDS))
def test_each_faq_question_is_platform_and_answered_by_its_article(question: str) -> None:
    """Asking an article's own question gets that article's answer."""
    assert classify_ticket_text(question, "")["category"] == "platform"
    ticket: TicketDict = {**TICKET, "subject": question, "description": ""}
    assert answer_from_faq(faq(), ticket) == articles()[question] + ANSWER_FOOTER


def test_a_question_the_faq_does_not_cover_is_flagged_for_the_team() -> None:
    """With no keyword matched, the answer says a person will reply."""
    ticket: TicketDict = {**TICKET, "subject": "Is there a dark mode?", "description": ""}
    assert answer_from_faq(faq(), ticket) == NO_ANSWER


def test_the_receipt_names_the_ticket_team_and_when() -> None:
    """A low ticket expects a reply within a working day; a high one is moved up the queue."""
    low = acknowledgement(TICKET, {"category": "billing", "severity": "low"})
    assert low == (
        "Hi ana, thanks for getting in touch. I've received your ticket T-1001 about a billing "
        "issue and passed it to our billing team. A member of the team is reviewing it now and "
        "will reply on this thread, usually within one working day."
    )
    high = acknowledgement(TICKET, {"category": "technical", "severity": "high"})
    assert "our engineering team. Because this looks urgent" in high
    assert high.endswith("will reply on this thread as soon as possible.")


def ask(prompt: str) -> str:
    """Send one prompt to the responder."""
    return helpdesk_responder([HumanMessage(prompt)])


def test_the_responder_tells_the_four_prompts_apart() -> None:
    """Each instruction gets its own rule, decided by the ticket alone."""
    billing = {"category": "billing", "severity": "low"}
    assert json.loads(ask(f"{CLASSIFY_INSTRUCTION}\n{ticket_text(TICKET)}")) == billing
    assert ask(f"{ANSWER_INSTRUCTION}\n\n{faq()}\n{ticket_text(TICKET)}") == NO_ANSWER
    receipt = ask(
        classified_prompt(
            ACKNOWLEDGE_INSTRUCTION, TICKET, {"category": "billing", "severity": "low"}
        )
    )
    assert receipt.startswith("Hi ana")
    draft = ask(
        classified_prompt(DRAFT_INSTRUCTION, TICKET, {"category": "billing", "severity": "low"})
    )
    assert draft.startswith("Thanks for writing in about billing.")


@pytest.mark.parametrize(
    "prompt", ["What is two plus two?", f"Write a poem.\n{ticket_text(TICKET)}"]
)
def test_any_other_prompt_is_refused(prompt: str) -> None:
    """A prompt with no ticket, or an instruction the mock does not know, raises."""
    with pytest.raises(UnknownPrompt):
        ask(prompt)
