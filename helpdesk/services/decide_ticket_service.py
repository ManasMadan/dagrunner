"""Deciding a ticket that waits for review."""

from core.types import JsonObject
from helpdesk.errors.no_run_error import NoRun
from helpdesk.protocols.decide_ticket_protocol import Outcome
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets


class DecideTicket:
    """Sends the admin's choice to the ticket's paused run.

    Both send buttons approve, with the edited reply and the resolution as the approval's
    response; Reject rejects. The ticket's status follows when the reply is delivered, or when
    the rejected run is next read.
    """

    def __init__(self, store: Tickets, platform: Platform) -> None:
        """Take the store and the platform."""
        self._store = store
        self._platform = platform

    def execute(self, ticket_id: str, outcome: Outcome, reply: str, admin: str) -> None:
        """Approve the run with the reply and resolution, or reject it."""
        ticket = self._store.get(ticket_id)
        if ticket.run_id is None:
            raise NoRun(ticket_id)
        if outcome == "reject":
            self._platform.decide(ticket.run_id, "reject", admin, None)
        else:
            response: JsonObject = {"reply": reply, "resolution": outcome}
            self._platform.decide(ticket.run_id, "approve", admin, response)
