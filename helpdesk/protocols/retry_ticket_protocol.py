"""The operation that retries a failed ticket."""

from typing import Protocol


class TicketRetrier(Protocol):
    """Replays a failed ticket's run and moves the ticket back to received."""

    def execute(self, ticket_id: str) -> None:
        """Replay the run, then fire `retry`."""
        ...
