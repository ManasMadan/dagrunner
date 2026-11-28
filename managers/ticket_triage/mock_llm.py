"""The mock LLM's rules for ticket_triage: keywords for the classification, a template per reply.

The mock chat model in `modules/llm` knows nothing about tickets; it asks `triage_responder`
for every answer. The rules are listed in this manager's README.
"""

import json
from collections.abc import Sequence

from langchain_core.messages import BaseMessage

from managers.ticket_triage.errors import UnknownPrompt
from managers.ticket_triage.prompts import CLASSIFY_INSTRUCTION, REPLY_INSTRUCTION, TICKET_LINE
from managers.ticket_triage.schemas import Category, ClassificationDict, Severity

HIGH_SEVERITY = ("outage", "breach", "data loss")
MEDIUM_SEVERITY = ("error", "crash", "bug", "broken")
# The first category with a matching word wins, so a breach is security even when it is also
# an outage.
CATEGORY_WORDS: tuple[tuple[Category, tuple[str, ...]], ...] = (
    ("security", ("breach", "phishing", "hacked")),
    ("billing", ("invoice", "refund", "charge")),
    ("account", ("password", "login", "account")),
    ("technical", ("error", "crash", "outage", "bug", "data loss")),
)
REPLIES: dict[Category, str] = {
    "billing": "Thanks for writing in about billing. I have passed this to our billing team, "
    "who will put it right and reply within one working day.",
    "technical": "Thanks for reporting this. Our engineers are looking into it now, and I "
    "will write again as soon as we know more.",
    "account": "Thanks for getting in touch about your account. Please use the reset link "
    "on the sign-in page; if that does not work, reply here and I will help.",
    "security": "Thank you for telling us. Our security team is treating this as urgent "
    "and will contact you directly within the hour.",
    "other": "Thanks for your message. I have shared it with the team, and we will get "
    "back to you soon.",
}


def classify_text(text: str) -> ClassificationDict:
    """Apply the keyword rules to a ticket's text."""
    lowered = text.lower()
    severity = _severity(lowered)
    for category, words in CATEGORY_WORDS:
        if any(word in lowered for word in words):
            return {"category": category, "severity": severity}
    return {"category": "other", "severity": severity}


def _severity(lowered: str) -> Severity:
    """Return the highest severity one of whose words is in the lower-cased text."""
    if any(word in lowered for word in HIGH_SEVERITY):
        return "high"
    if any(word in lowered for word in MEDIUM_SEVERITY):
        return "medium"
    return "low"


def triage_responder(messages: Sequence[BaseMessage]) -> str:
    """Answer one of the two prompts the nodes write, told apart by their instruction.

    The instruction is the real prompt's own text, so a real model is sent nothing that is
    there only for the mock. Only the first message is read: a re-ask adds a message naming
    the error, and the ticket the rules look at is the same. Raises `UnknownPrompt` for any
    other prompt.
    """
    prompt = messages[0].text
    first_line = prompt.partition("\n")[0]
    _, found, ticket = prompt.partition(TICKET_LINE)
    if not found:
        raise UnknownPrompt(first_line)
    classification = classify_text(ticket)
    if prompt.startswith(CLASSIFY_INSTRUCTION):
        return json.dumps(classification)
    if prompt.startswith(REPLY_INSTRUCTION):
        return REPLIES[classification["category"]]
    raise UnknownPrompt(first_line)
