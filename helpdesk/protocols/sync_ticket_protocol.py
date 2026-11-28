"""The operation that brings a ticket in step with its run."""

from typing import Protocol

from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket


class TicketSyncer(Protocol):
    """Reads a ticket's run and fires the event its state calls for."""

    def execute(self, ticket: Ticket) -> tuple[Ticket, RunSnapshot | None]:
        """Return the ticket after any event its run's state called for, and the run."""
        ...

    def in_flight(self, tickets: list[Ticket]) -> list[Ticket]:
        """Sync the tickets still waiting on their run and return every ticket."""
        ...
