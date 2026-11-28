"""The operation that decides a ticket waiting for review."""

from typing import Literal, Protocol

type Outcome = Literal["closed", "open", "reject"]


class TicketDecider(Protocol):
    """Sends the admin's choice to the ticket's paused run."""

    def execute(self, ticket_id: str, outcome: Outcome, reply: str, admin: str) -> None:
        """Approve the run with the reply and resolution, or reject it."""
        ...
