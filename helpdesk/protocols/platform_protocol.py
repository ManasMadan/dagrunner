"""What the helpdesk needs from dagrunner."""

from typing import Literal, Protocol

from core.types import JsonObject
from helpdesk.dto.run_snapshot_dto import RunSnapshot


class Platform(Protocol):
    """Submits a ticket's run, reads it, and decides its review."""

    def submit(self, ticket_id: str, ticket: JsonObject) -> str:
        """Start the `helpdesk` workflow for the ticket, once per ticket ID; return the run ID."""
        ...

    def run(self, run_id: str) -> RunSnapshot:
        """Read the run."""
        ...

    def decide(
        self,
        run_id: str,
        decision: Literal["approve", "reject"],
        decided_by: str,
        response: JsonObject | None,
    ) -> None:
        """Approve the paused run with the admin's response, or reject it."""
        ...
