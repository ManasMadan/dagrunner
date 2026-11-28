"""Bringing a ticket in step with its run's state."""

from core.clock import Clock
from helpdesk.dto.message_dto import Message
from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.errors.platform_unavailable_error import PlatformUnavailable
from helpdesk.machines.ticket_machine import TICKET_MACHINE
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets

# The run states a ticket follows, and the event each fires. A cancelled run will not answer
# either, so to the ticket it is a failure too.
EVENT_FOR_RUN_STATE = {
    "awaiting_approval": TicketEvent.AWAIT_REVIEW,
    "rejected": TicketEvent.REJECT,
    "failed": TicketEvent.FAIL,
    "cancelled": TicketEvent.FAIL,
}
IN_FLIGHT = frozenset({TicketStatus.RECEIVED, TicketStatus.AWAITING_REVIEW})
NOTES = {TicketEvent.REJECT: "This ticket was closed without a reply."}


class SyncTicket:
    """Reads a ticket's run and fires the event its state calls for, when the ticket's status
    permits it. It runs whenever a page reads a ticket; there is no background poller."""

    def __init__(self, store: Tickets, platform: Platform, clock: Clock) -> None:
        """Take the store, the platform and the clock."""
        self._store = store
        self._platform = platform
        self._clock = clock

    def execute(self, ticket: Ticket) -> tuple[Ticket, RunSnapshot | None]:
        """Return the ticket after any event its run's state called for, and the run.

        With dagrunner out of reach the ticket is shown as it was stored, with no run.
        """
        if ticket.run_id is None:
            return ticket, None
        try:
            run = self._platform.run(ticket.run_id)
        except PlatformUnavailable:
            return ticket, None
        event = EVENT_FOR_RUN_STATE.get(run.state)
        if event is None or not TICKET_MACHINE.can_fire(event, ticket.status):
            return ticket, run
        now = self._clock.now()
        note = Message(Author.SYSTEM, "", NOTES[event], now) if event in NOTES else None
        return self._store.fire(ticket.id, event, ticket.status, now, note), run

    def in_flight(self, tickets: list[Ticket]) -> list[Ticket]:
        """Sync the tickets still waiting on their run, for a list page; the rest are final as
        far as the run is concerned and are not read again."""
        return [self.execute(t)[0] if t.status in IN_FLIGHT else t for t in tickets]
