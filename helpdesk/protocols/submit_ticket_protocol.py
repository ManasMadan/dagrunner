"""The operation that takes a new ticket."""

from typing import Protocol

from helpdesk.dto.ticket_dto import Ticket


class TicketSubmitter(Protocol):
    """Stores a ticket and starts its run."""

    def execute(self, customer: str, subject: str, description: str) -> Ticket:
        """Store the ticket and start its run; return the ticket."""
        ...
