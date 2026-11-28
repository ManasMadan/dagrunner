"""The text of the two prompts ticket_triage sends, shared by the nodes and the mock rules.

Both read it from here: the nodes import the settings, which import the mock rules, so the mock
cannot import it from the nodes. A prompt starts with its instruction and ends with the ticket,
and the mock tells the two apart by that instruction, so a real model is sent nothing that
exists only for the mock.
"""

from managers.ticket_triage.schemas import TicketDict

CLASSIFY_INSTRUCTION = (
    "Classify this support ticket. The category is one of billing, technical, account, "
    "security or other. The severity is high for an outage, a security breach or data loss, "
    "medium for an error, a crash or something broken that the customer can work around, "
    "and low otherwise."
)
REPLY_INSTRUCTION = "Write a short, friendly reply to this support ticket, which was classified as"
# The line `ticket_text` puts between a prompt's instruction and its ticket. The mock rules read
# only what follows it, so a word in the instruction can never decide the answer.
TICKET_LINE = "\nTicket:\n"


def ticket_text(ticket: TicketDict) -> str:
    """Write the ticket as the prompts end with it, after the `Ticket:` line."""
    return f"Ticket:\n{ticket['subject']}\n{ticket['description']}"
