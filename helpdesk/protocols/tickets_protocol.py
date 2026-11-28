"""What the helpdesk needs from wherever tickets are kept."""

from datetime import datetime
from typing import Protocol

from helpdesk.dto.delivery_dto import Delivery
from helpdesk.dto.delivery_request_dto import DeliveryRequest
from helpdesk.dto.message_dto import Message
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus


class Tickets(Protocol):
    """Stores tickets and their threads, moves them through the ticket machine and applies
    deliveries once per key."""

    def create(self, customer: str, subject: str, description: str, at: datetime) -> Ticket:
        """Store a new ticket in `received`, with the customer's message as its thread."""
        ...

    def get(self, ticket_id: str) -> Ticket:
        """Return the ticket with its thread, or raise `TicketNotFound`."""
        ...

    def list(self, customer: str | None = None) -> list[Ticket]:
        """Return every ticket, or one customer's, newest first."""
        ...

    def set_run(self, ticket_id: str, run_id: str, at: datetime) -> Ticket:
        """Record the run the ticket was submitted as."""
        ...

    def fire(
        self,
        ticket_id: str,
        event: TicketEvent,
        expected: TicketStatus,
        at: datetime,
        note: Message | None = None,
    ) -> Ticket:
        """Fire `event` on a ticket still in `expected`, adding `note`; a ticket that moved on
        is returned as it is."""
        ...

    def add_message(self, ticket_id: str, message: Message) -> Ticket:
        """Add a message to a live ticket's thread, or raise `TicketFinished`."""
        ...

    def deliver(self, key: str, request: DeliveryRequest, at: datetime) -> tuple[Delivery, bool]:
        """Apply a delivery once per key; return it, and whether it was a duplicate."""
        ...
