"""The error for a decision made on a page that is out of date."""

from helpdesk.errors.base_error import HelpdeskError


class TicketChanged(HelpdeskError):
    """The run re-planned, moved on or saw a newer customer message since the admin's page was
    drawn, so the click is refused and the page reloads with the latest proposal."""

    type = "ticket_changed"

    def __init__(self) -> None:
        """Say what happened."""
        super().__init__("This ticket changed; here is the latest")
