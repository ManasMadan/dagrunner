"""A ticket and its thread."""

from dataclasses import dataclass
from datetime import datetime

from helpdesk.dto.message_dto import Message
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
