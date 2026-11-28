"""The error for a ticket ID the helpdesk does not hold."""

from helpdesk.errors.base_error import HelpdeskError


class TicketNotFound(HelpdeskError):
    """No ticket has this ID."""

    type = "ticket_not_found"

    def __init__(self, ticket_id: str) -> None:
        """Name the ticket that was not found."""
        super().__init__(f"no ticket {ticket_id}")
        self.ticket_id = ticket_id
