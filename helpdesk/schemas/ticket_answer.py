"""A ticket, as `GET /api/tickets/{id}` shows it."""

from datetime import datetime

from pydantic import BaseModel

from core.types import JsonObject
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.schemas.message_answer import MessageAnswer


class TicketAnswer(BaseModel):
    """A ticket with its status, its run, its thread and the proposal its run waits with."""

    id: str
    customer: str
    subject: str
    description: str
    status: str
    run_id: str | None
    created_at: datetime
    updated_at: datetime
    messages: list[MessageAnswer]
    proposal: JsonObject | None

    @classmethod
    def of(cls, ticket: Ticket, proposal: JsonObject | None) -> TicketAnswer:
        """Build the answer from a ticket and the proposal its run waits with, if any."""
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
            proposal=proposal,
        )
