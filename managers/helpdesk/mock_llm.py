"""The mock LLM's rules for helpdesk: keywords for the classification and the FAQ answer, and a
template for the receipt and each draft.

The mock chat model in `modules/llm` knows nothing about tickets; it asks `helpdesk_responder`
for every answer. The rules are listed in this manager's README.
"""

import json
import re
from collections.abc import Sequence

from langchain_core.messages import BaseMessage

from managers.helpdesk.errors import UnknownPrompt
from managers.helpdesk.prompts import (
    ACKNOWLEDGE_INSTRUCTION,
    ANSWER_INSTRUCTION,
    CLASSIFY_INSTRUCTION,
    DRAFT_INSTRUCTION,
    TICKET_LINE,
)
from managers.helpdesk.schemas import Category, ClassificationDict, Severity, TicketDict

QUESTION_STARTS = ("how", "where", "can i", "does", "do you", "what", "is there", "which")
HIGH_SEVERITY = ("outage", "down", "breach", "hacked", "data loss", "lost data", "leak")
MEDIUM_SEVERITY = ("error", "crash", "bug", "broken")
# The first category with a matching word wins, so a breach is security even when it is also
# an outage.
CATEGORY_WORDS: tuple[tuple[Category, tuple[str, ...]], ...] = (
    ("security", ("breach", "phishing", "hacked", "leak")),
    ("billing", ("invoice", "refund", "charge", "charged", "payment")),
    ("account", ("login", "locked", "2fa", "sign in", "signin")),
    ("technical", ("error", "crash", "bug", "broken", "outage", "down", "slow", "500")),
)
# Keywords for each help article, by its question in the FAQ.
FAQ_KEYWORDS: dict[str, tuple[str, ...]] = {
    "How do I export my data?": ("export", "download", "csv"),
    "How do I reset my password?": ("password", "reset", "forgot"),
    "How do I invite teammates?": ("invite", "teammate", "teammates", "team", "seat", "member"),
    "What plans do you offer?": ("price", "pricing", "plan", "plans", "upgrade", "cost"),
    "Where do I get an API key?": ("api", "key", "token", "integration"),
    "How do I delete my account?": ("delete", "close my account", "remove account"),
}
ANSWER_FOOTER = "\n\nIf that doesn't answer it, reply here and a person will pick it up."
NO_ANSWER = (
    "I couldn't find that in our help articles, so I've flagged your question for the team. "
    "Someone will reply here soon."
)
TEAM: dict[Category, str] = {
    "platform": "product",
    "billing": "billing",
    "security": "security",
    "account": "accounts",
    "technical": "engineering",
    "other": "support",
}
AREA: dict[Category, str] = {
    "platform": "a product question",
    "billing": "a billing issue",
    "security": "a possible security problem",
    "account": "trouble with your account",
    "technical": "a technical problem",
    "other": "your request",
}
DRAFTS: dict[Category, str] = {
    "platform": "Thanks for your question. I've passed it to our product team, who will reply "
    "here soon.",
    "billing": "Thanks for writing in about billing. I have passed this to our billing team, "
    "who will put it right and reply within one working day.",
    "security": "Thank you for telling us. Our security team is treating this as urgent and "
    "will contact you shortly. Please don't share your password with anyone in the meantime.",
    "account": "Sorry you're having trouble getting into your account. I've asked our "
    "accounts team to look at it, and they'll get back to you within a few hours.",
    "technical": "Thanks for the report, and sorry for the trouble. I've passed the details to "
    "our engineers, who will investigate and update you here.",
    "other": "Thanks for getting in touch. I've passed your message to the right team, and "
    "someone will reply soon.",
}
_TICKET = re.compile(
    r"ID: (?P<id>.*)\nCustomer: (?P<customer>.*)\nSubject: (?P<subject>.*)\n"
    r"Description: (?P<description>.*)",
    re.DOTALL,
)
_ARTICLE = re.compile(r"^## (?P<question>.+)\n(?P<answer>.+)$", re.MULTILINE)


def has_word(text: str, word: str) -> bool:
    """Tell whether `word` is in `text` as a whole word, so "blocked" is not "locked"."""
    return re.search(rf"\b{re.escape(word)}\b", text) is not None


def classify_ticket_text(subject: str, description: str) -> ClassificationDict:
    """Apply the keyword rules: a question with no other category's word is `platform`."""
    text = f"{subject}\n{description}".lower()
    matching: list[Category] = [
        c for c, words in CATEGORY_WORDS if any(has_word(text, w) for w in words)
    ]
    category: Category = matching[0] if matching else "other"
    if category == "other" and _is_question(subject.lower().strip()):
        return {"category": "platform", "severity": "low"}
    return {"category": category, "severity": _severity(text)}


def _is_question(subject: str) -> bool:
    """Tell whether a lower-cased subject asks a question."""
    return subject.endswith("?") or any(
        re.match(rf"{re.escape(start)}\b", subject) for start in QUESTION_STARTS
    )


def _severity(text: str) -> Severity:
    """Return the highest severity one of whose words is in the lower-cased text."""
    if any(has_word(text, word) for word in HIGH_SEVERITY):
        return "high"
    if any(has_word(text, word) for word in MEDIUM_SEVERITY):
        return "medium"
    return "low"


def answer_from_faq(faq: str, ticket: TicketDict) -> str:
    """Give the help article whose keywords the ticket matches most, or say a person will reply.

    On a tie the article that comes first in the FAQ wins.
    """
    text = f"{ticket['subject']} {ticket['description']}".lower()
    best, score = None, 0
    for article in _ARTICLE.finditer(faq):
        keywords = FAQ_KEYWORDS.get(article["question"], ())
        matched = sum(has_word(text, keyword) for keyword in keywords)
        if matched > score:
            best, score = article["answer"], matched
    return NO_ANSWER if best is None else best + ANSWER_FOOTER


def acknowledgement(ticket: TicketDict, classification: ClassificationDict) -> str:
    """Write the receipt: the ticket, the team that has it, and when to expect a reply."""
    category, high = classification["category"], classification["severity"] == "high"
    urgent = (
        " Because this looks urgent, I've moved it to the front of the queue and alerted the "
        "on-call team."
        if high
        else ""
    )
    when = " as soon as possible" if high else ", usually within one working day"
    return (
        f"Hi {ticket['customer']}, thanks for getting in touch. I've received your ticket "
        f"{ticket['id']} about {AREA[category]} and passed it to our {TEAM[category]} team."
        f"{urgent} A member of the team is reviewing it now and will reply on this thread{when}."
    )


def helpdesk_responder(messages: Sequence[BaseMessage]) -> str:
    """Answer one of the four prompts the nodes write, told apart by their instruction.

    Only the first message is read, and only the ticket after the `Ticket:` line decides the
    answer. Raises `UnknownPrompt` for any other prompt.
    """
    prompt = messages[0].text
    first_line = prompt.partition("\n")[0]
    head, _, block = prompt.partition(TICKET_LINE)
    found = _TICKET.fullmatch(block)
    if found is None:
        raise UnknownPrompt(first_line)
    ticket: TicketDict = {
        "id": found["id"],
        "customer": found["customer"],
        "subject": found["subject"],
        "description": found["description"],
    }
    classification = classify_ticket_text(ticket["subject"], ticket["description"])
    if prompt.startswith(CLASSIFY_INSTRUCTION):
        return json.dumps(classification)
    if prompt.startswith(ANSWER_INSTRUCTION):
        return answer_from_faq(head, ticket)
    if prompt.startswith(ACKNOWLEDGE_INSTRUCTION):
        return acknowledgement(ticket, classification)
    if prompt.startswith(DRAFT_INSTRUCTION):
        return DRAFTS[classification["category"]]
    raise UnknownPrompt(first_line)
