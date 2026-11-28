"""A ticket and its thread."""

from dataclasses import dataclass
from datetime import datetime

from core.types import JsonValue
from helpdesk.dto.message_dto import Message
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_status import TicketStatus


@dataclass(frozen=True, slots=True)
class Ticket:
    """A ticket as it is stored: who sent it, what about, its status, its run and its thread."""

    id: str
    customer: str
    subject: str
    description: str
    status: TicketStatus
    run_id: str | None
    created_at: datetime
    updated_at: datetime
    messages: tuple[Message, ...]

    @property
    def customer_messages(self) -> int:
        """How many messages the customer has written, the first one included."""
        return sum(1 for m in self.messages if m.author == Author.CUSTOMER)

    def thread(self) -> list[JsonValue]:
        """The thread as the workflow keeps it, as `{author, body}` in order: the customer's
        messages, the admins' replies and the assistant's answer. The helpdesk's notes and the
        acknowledgement are left out, as the workflow never adds them to its own thread; with
        the acknowledgement in, the run would think the last word was ours and stop drafting."""
        return [
            {"author": m.author.value, "body": m.body}
            for m in self.messages
            if m.author != Author.SYSTEM and not m.acknowledgement
        ]
