"""The text of the four prompts helpdesk sends, shared by the nodes and the mock rules.

A prompt starts with its instruction and ends with the ticket, and the mock tells them apart by
that instruction, so a real model is sent nothing that exists only for the mock.
"""

from functools import cache
from pathlib import Path

from managers.helpdesk.schemas import ClassificationDict, TicketDict

FAQ_PATH = Path(__file__).parent / "knowledge" / "faq.md"

CLASSIFY_INSTRUCTION = (
    "Classify this support ticket. The category is platform for a question about how to use "
    "the product, else one of billing, technical, account, security or other. The severity is "
    "high for an outage, a security breach or data loss, medium for an error, a crash or "
    "something broken that the customer can work around, and low otherwise."
)
ANSWER_INSTRUCTION = (
    "Answer this customer's question from the help articles below. If they do not cover it, "
    "say a person will reply."
)
ACKNOWLEDGE_INSTRUCTION = (
    "Write a short receipt for this support ticket: thank the customer by name, give the "
    "ticket ID, say which team has it and when to expect a reply, sooner for high severity. "
    "It was classified as"
)
DRAFT_INSTRUCTION = "Write a short, friendly reply to this support ticket, which was classified as"
# The line `ticket_text` puts before the ticket. The mock rules read only what follows it, so a
# word in an instruction or the help articles can never decide the answer.
TICKET_LINE = "\nTicket:\n"


def ticket_text(ticket: TicketDict) -> str:
    """Write the ticket as the prompts end with it, after the `Ticket:` line."""
    return (
        f"Ticket:\nID: {ticket['id']}\nCustomer: {ticket['customer']}\n"
        f"Subject: {ticket['subject']}\nDescription: {ticket['description']}"
    )


def classified_prompt(
    instruction: str, ticket: TicketDict, classification: ClassificationDict
) -> str:
    """Write a prompt whose instruction ends by naming the ticket's classification."""
    return (
        f"{instruction} {classification['category']}, {classification['severity']} severity."
        f"\n{ticket_text(ticket)}"
    )


@cache
def faq() -> str:
    """Read the help articles once per process."""
    return FAQ_PATH.read_text(encoding="utf-8")
