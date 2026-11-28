"""The error for a customer replying to a ticket that is no longer live."""

from helpdesk.errors.base_error import HelpdeskError


class TicketFinished(HelpdeskError):
    """The ticket is closed or failed, so its run takes no more messages."""

    type = "ticket_finished"

    def __init__(self, ticket_id: str, status: str) -> None:
        """Name the ticket and its status."""
        super().__init__(f"ticket {ticket_id} is {status}; please open a new one")
