"""A ticket, as `GET /api/tickets/{id}` shows it."""

from datetime import datetime

from pydantic import BaseModel

from helpdesk.dto.ticket_dto import Ticket
from helpdesk.schemas.message_answer import MessageAnswer


class TicketAnswer(BaseModel):
    """A ticket with its status, its run and its thread."""

    id: str
    customer: str
    subject: str
    description: str
    status: str
    run_id: str | None
    created_at: datetime
    updated_at: datetime
    messages: list[MessageAnswer]

    @classmethod
    def of(cls, ticket: Ticket) -> TicketAnswer:
        """Build the answer from a ticket."""
        return cls(
            id=ticket.id,
            customer=ticket.customer,
            subject=ticket.subject,
            description=ticket.description,
            status=ticket.status,
            run_id=ticket.run_id,
            created_at=ticket.created_at,
            updated_at=ticket.updated_at,
            messages=[
                MessageAnswer(author=m.author, name=m.name, body=m.body, at=m.at)
                for m in ticket.messages
            ],
        )
