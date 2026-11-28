import json
import re

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from managers.helpdesk.errors import UnknownPrompt
from managers.helpdesk.mock_llm import (
    ANSWER_FOOTER,
    DRAFTS,
    FAQ_KEYWORDS,
    NO_ANSWER,
    REFUND_DECLINED_DRAFT,
    REFUND_DONE_DRAFT,
    RESET_DECLINED_DRAFT,
    RESET_DONE_DRAFT,
    SIGN_OFF,
    acknowledgement,
    answer_from_faq,
    classify_ticket_text,
    helpdesk_responder,
)
from managers.helpdesk.prompts import (
    ACKNOWLEDGE_INSTRUCTION,
    ANSWER_INSTRUCTION,
    CLASSIFY_INSTRUCTION,
    classified_prompt,
    faq,
    propose_prompt,
    ticket_text,
)
from managers.helpdesk.schemas import ClassificationDict, ThreadEntry, TicketDict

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
    """Send one prompt that is answered with text to the responder."""
    answer = helpdesk_responder([HumanMessage(prompt)])
    assert isinstance(answer, str)
    return answer


BILLING: ClassificationDict = {"category": "billing", "severity": "low"}


def propose(
    *messages: str, done: tuple[str, ...] = (), declined: tuple[str, ...] = ()
) -> AIMessage:
    """Ask for a proposal on a thread of alternating customer and admin messages."""
    thread: list[ThreadEntry] = [
        {"author": "customer" if i % 2 == 0 else "admin", "body": body}
        for i, body in enumerate(messages)
    ]
    prompt = propose_prompt(TICKET, BILLING, thread, list(done), list(declined))
    answer = helpdesk_responder([HumanMessage(prompt)])
    assert isinstance(answer, AIMessage)
    return answer


def calls(message: AIMessage) -> list[tuple[str, dict[str, object]]]:
    """The tool calls of an answer, as (name, args)."""
    return [(call["name"], dict(call["args"])) for call in message.tool_calls]


@pytest.mark.parametrize(
    "message", ["Thanks!", "Thank you so much", "It works now.", "Sorted, that's all"]
)
def test_thanks_suggests_closing(message: str) -> None:
    """The customer saying it is solved gets a sign-off and a close_ticket call."""
    answer = propose(message)
    assert answer.text == SIGN_OFF
    assert calls(answer) == [("close_ticket", {"reason": "The customer says it is solved."})]


@pytest.mark.parametrize(
    ("message", "amount"),
    [
        ("I was charged twice for November, $49.", 49.0),
        ("Please refund 12.50 to me", 12.5),
        ("Refund me, order 1234", None),
    ],
)
def test_a_refund_request_calls_issue_refund_with_the_amount(
    message: str, amount: float | None
) -> None:
    """A refund word calls issue_refund with the message and the first amount in it, and
    drafts nothing: the reply is drafted once the admin has decided."""
    answer = propose(message)
    assert answer.text == ""
    assert calls(answer) == [("issue_refund", {"reason": message, "amount_usd": amount})]


def test_a_locked_account_calls_reset_password() -> None:
    """An account word calls reset_password."""
    answer = propose("I can't log in, password not working.")
    assert answer.text == ""
    assert calls(answer) == [
        ("reset_password", {"reason": "I can't log in, password not working."})
    ]


@pytest.mark.parametrize(
    ("message", "tool", "done_draft", "declined_draft"),
    [
        ("I was charged twice", "issue_refund", REFUND_DONE_DRAFT, REFUND_DECLINED_DRAFT),
        ("password still broken", "reset_password", RESET_DONE_DRAFT, RESET_DECLINED_DRAFT),
    ],
)
def test_once_decided_a_tool_is_not_called_again_and_the_reply_says_what_happened(
    message: str, tool: str, done_draft: str, declined_draft: str
) -> None:
    """After the admin's decision the same words get no tool call, and a draft for done (with
    the external reference) or for declined."""
    done = propose(message, done=(f"{tool} (reference R-1)",))
    assert (done.text, calls(done)) == (done_draft.format(reference="R-1"), [])
    assert "R-1" in done.text
    declined = propose(message, declined=(tool,))
    assert (declined.text, calls(declined)) == (declined_draft, [])


def test_only_the_last_customer_message_is_read() -> None:
    """An earlier refund request does not make every later turn propose a refund."""
    answer = propose("I was charged twice", "Refunded.", "When will it\narrive?")
    assert (answer.text, calls(answer)) == (DRAFTS["billing"], [])
    # A body over several lines is read whole.
    assert calls(propose("Hello\nI was locked out")) == [
        ("reset_password", {"reason": "Hello\nI was locked out"})
    ]


def test_a_thread_with_no_customer_message_gets_the_category_draft() -> None:
    """With nothing from the customer, no rule but the category's draft matches."""
    prompt = propose_prompt(TICKET, BILLING, [], [], [])
    answer = helpdesk_responder([HumanMessage(prompt)])
    assert isinstance(answer, AIMessage)
    assert (answer.text, answer.tool_calls) == (DRAFTS["billing"], [])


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
    assert propose("Hello there").text == DRAFTS["billing"]


@pytest.mark.parametrize(
    "prompt", ["What is two plus two?", f"Write a poem.\n{ticket_text(TICKET)}"]
)
def test_any_other_prompt_is_refused(prompt: str) -> None:
    """A prompt with no ticket, or an instruction the mock does not know, raises."""
    with pytest.raises(UnknownPrompt):
        ask(prompt)
