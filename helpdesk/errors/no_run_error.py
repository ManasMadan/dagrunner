"""The error for deciding a ticket that has no run."""

from helpdesk.errors.base_error import HelpdeskError


class NoRun(HelpdeskError):
    """The ticket was never submitted as a run, so there is nothing to decide."""

    type = "no_run"

    def __init__(self, ticket_id: str) -> None:
        """Name the ticket."""
        super().__init__(f"ticket {ticket_id} has no run")
