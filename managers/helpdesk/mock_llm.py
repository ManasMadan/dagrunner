"""The mock LLM's rules for helpdesk: keywords for the classification, the FAQ answer and each
proposal's tool call, and a template for the receipt and each draft.

The mock chat model in `modules/llm` knows nothing about tickets; it asks `helpdesk_responder`
for every answer. The rules are listed in this manager's README.
"""

import json
import re
from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, ToolCall

from managers.helpdesk.errors import UnknownPrompt
from managers.helpdesk.prompts import (
    ACKNOWLEDGE_INSTRUCTION,
    ANSWER_INSTRUCTION,
    CLASSIFY_INSTRUCTION,
    PROPOSE_INSTRUCTION,
    THREAD_LINE,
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
THANKS_WORDS = ("thanks", "thank you", "solved", "sorted", "fixed", "works now", "that's all")
REFUND_WORDS = ("refund", "charged", "charge", "twice")
RESET_WORDS = ("password", "locked", "login", "sign in")
SIGN_OFF = "Glad that's sorted. I'll close this ticket now; reply here any time if it comes back."
SOLVED = "The customer says it is solved."
REFUND_DRAFT = (
    "Sorry about that. I've issued a refund for the duplicate charge; it will reach your card "
    "in 5 to 10 working days."
)
RESET_DRAFT = "I've sent a password reset link to the email on your account. It works for one hour."
REFUND_DECLINED_DRAFT = (
    "I've looked into this and I'm afraid we can't refund this charge. Here's why: ..."
)
_AMOUNT = re.compile(r"\$(?P<dollars>\d+(?:\.\d+)?)|\b(?P<cents>\d+\.\d\d)\b")
# A thread entry starts a line with its author; a body may run over several lines.
_ENTRY = re.compile(r"^(customer|admin|assistant): ", re.MULTILINE)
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


def _listed(head: str, name: str) -> list[str]:
    """Read the tools on the propose prompt's `Done:` or `Declined:` line."""
    listed = "".join(re.findall(rf"^{name}: (.*)$", head, re.MULTILINE)[:1])
    return [tool for tool in listed.split(", ") if tool not in {"", "none"}]


def last_customer_message(thread: str) -> str:
    """Return the last customer entry of the propose prompt's thread, or "" with none."""
    parts = _ENTRY.split(thread)
    bodies = [
        body.strip()
        for author, body in zip(parts[1::2], parts[2::2], strict=True)
        if author == "customer"
    ]
    return "".join(bodies[-1:])


def _amount(message: str) -> float | None:
    """Return the first `$N` or `N.NN` in the message, or None."""
    found = _AMOUNT.search(message)
    return None if found is None else float(found["dollars"] or found["cents"])


def _call(name: str, args: dict[str, object]) -> list[ToolCall]:
    """Return one tool call, as a model's answer carries it."""
    return [{"name": name, "args": args, "id": f"mock-{name}", "type": "tool_call"}]


def proposal(category: Category, message: str, done: list[str], declined: list[str]) -> AIMessage:
    """Draft the next reply to the customer's last message, with at most one tool call.

    The first rule that matches wins: thanks suggests closing; a refund or a locked account
    calls its tool unless it was done or declined already; anything else gets the category's
    draft, which after a declined refund says so.
    """
    text, used = message.lower(), {*done, *declined}
    if any(has_word(text, word) for word in THANKS_WORDS):
        return AIMessage(SIGN_OFF, tool_calls=_call("close_ticket", {"reason": SOLVED}))
    if "issue_refund" not in used and any(has_word(text, word) for word in REFUND_WORDS):
        args: dict[str, object] = {"reason": message, "amount_usd": _amount(message)}
        return AIMessage(REFUND_DRAFT, tool_calls=_call("issue_refund", args))
    if "reset_password" not in used and any(has_word(text, word) for word in RESET_WORDS):
        return AIMessage(RESET_DRAFT, tool_calls=_call("reset_password", {"reason": message}))
    if category == "billing" and "issue_refund" in declined:
        return AIMessage(REFUND_DECLINED_DRAFT)
    return AIMessage(DRAFTS[category])


def helpdesk_responder(messages: Sequence[BaseMessage]) -> str | AIMessage:
    """Answer one of the four prompts the nodes write, told apart by their instruction.

    Only the first message is read, and only the ticket after the `Ticket:` line decides the
    answer; for the propose prompt, the last customer message of the thread and the `Done:`
    and `Declined:` lines too. Raises `UnknownPrompt` for any other prompt.
    """
    prompt = messages[0].text
    first_line = prompt.partition("\n")[0]
    head, _, block = prompt.partition(TICKET_LINE)
    ticket_block, _, thread = block.partition(THREAD_LINE)
    found = _TICKET.fullmatch(ticket_block)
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
    if prompt.startswith(PROPOSE_INSTRUCTION):
        return proposal(
            classification["category"],
            last_customer_message(thread),
            _listed(head, "Done"),
            _listed(head, "Declined"),
        )
    raise UnknownPrompt(first_line)
