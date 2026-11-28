"""The operation that brings a ticket in step with its run."""

from typing import Protocol

from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket


class TicketSyncer(Protocol):
    """Reads a ticket's run and does what its state calls for."""

    def execute(self, ticket: Ticket) -> tuple[Ticket, RunSnapshot | None]:
        """Return the ticket after anything its run called for, and the run."""
        ...

    def live(self, tickets: list[Ticket]) -> list[Ticket]:
        """Sync the live tickets and return every ticket."""
        ...
