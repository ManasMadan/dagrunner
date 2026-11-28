"""The text of the four prompts helpdesk sends, shared by the nodes and the mock rules.

A prompt starts with its instruction and ends with the ticket, and the mock tells them apart by
that instruction, so a real model is sent nothing that exists only for the mock.
"""

from functools import cache
from pathlib import Path

from managers.helpdesk.schemas import ClassificationDict, ThreadEntry, TicketDict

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
PROPOSE_INSTRUCTION = (
    "Draft the next short, friendly reply to the customer on this support ticket, answering "
    "the thread below. Call at most one tool; an admin approves a refund or a reset before it "
    "runs, and you will be asked again afterwards to write the reply. Call close_ticket when the "
    "customer's problem looks solved. Never promise an action you did not call a tool for. Done "
    "lists the actions already taken, with their references, and Declined the ones an admin "
    "refused; do not call either again, but tell the customer what happened. "
    "It was classified as"
)
# The line `ticket_text` puts before the ticket. The mock rules read only what follows it, so a
# word in an instruction or the help articles can never decide the answer.
TICKET_LINE = "\nTicket:\n"
# The line the propose prompt puts between the ticket and the thread.
THREAD_LINE = "\nThread:\n"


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


def propose_prompt(
    ticket: TicketDict,
    classification: ClassificationDict,
    thread: list[ThreadEntry],
    done: list[str],
    declined: list[str],
) -> str:
    """Write the propose prompt: the instruction and classification, the actions taken (each
    as `tool (reference ...)`) and refused, the ticket, then the thread one `author: body`
    entry per line."""
    head = classified_prompt(PROPOSE_INSTRUCTION, ticket, classification)
    instruction, _, ticket_block = head.partition(TICKET_LINE)
    lines = "\n".join(f"{entry['author']}: {entry['body']}" for entry in thread)
    return (
        f"{instruction}\nDone: {', '.join(done) or 'none'}\n"
        f"Declined: {', '.join(declined) or 'none'}{TICKET_LINE}{ticket_block}{THREAD_LINE}{lines}"
    )


@cache
def faq() -> str:
    """Read the help articles once per process."""
    return FAQ_PATH.read_text(encoding="utf-8")
