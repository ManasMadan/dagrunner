"""Bringing a ticket in step with its run."""

from core.clock import Clock
from core.logging import setup_logger
from helpdesk.dto.message_dto import Message
from helpdesk.dto.proposal_dto import Proposal
from helpdesk.dto.run_snapshot_dto import RunSnapshot
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.errors.platform_unavailable_error import PlatformUnavailable
from helpdesk.machines.ticket_machine import LIVE, TICKET_MACHINE
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets

logger = setup_logger(__name__)

# The finished run states a ticket follows, and the event each fires. A cancelled run will not
# answer either, so to the ticket it is a failure too.
EVENT_FOR_RUN_STATE = {
    "rejected": TicketEvent.REJECT,
    "failed": TicketEvent.FAIL,
    "cancelled": TicketEvent.FAIL,
}
NOTES = {TicketEvent.REJECT: "This ticket was closed without a reply."}
# Who the platform records as deciding the resume a customer's reply causes.
HELPDESK = "helpdesk"


class SyncTicket:
    """Reads a live ticket's run and acts on what it finds. It runs whenever a page reads a
    ticket and right after a customer replies; there is no background poller.

    A paused run whose proposal saw fewer customer messages than the ticket now has is behind,
    so it is resumed with the new thread to plan again. A paused run waiting on the admin puts
    the ticket in review. A finished run closes or fails the ticket.
    """

    def __init__(self, store: Tickets, platform: Platform, clock: Clock) -> None:
        """Take the store, the platform and the clock."""
        self._store = store
        self._platform = platform
        self._clock = clock

    def execute(self, ticket: Ticket) -> tuple[Ticket, RunSnapshot | None]:
        """Return the ticket after anything its run called for, and the run as it now is.

        With dagrunner out of reach the ticket is shown as it was stored, with no run.
        """
        if ticket.run_id is None:
            return ticket, None
        try:
            run = self._platform.run(ticket.run_id)
            if run.proposal is not None and run.state == "awaiting_approval":
                return self._paused(ticket, ticket.run_id, run, run.proposal)
        except PlatformUnavailable:
            return ticket, None
        return self._fire(ticket, EVENT_FOR_RUN_STATE.get(run.state)), run

    def live(self, tickets: list[Ticket]) -> list[Ticket]:
        """Sync the live tickets, for a list page; closed and failed ones are not read again."""
        return [self.execute(t)[0] if t.status in LIVE else t for t in tickets]

    def _paused(
        self, ticket: Ticket, run_id: str, run: RunSnapshot, proposal: Proposal
    ) -> tuple[Ticket, RunSnapshot]:
        """Resume a run that is behind the thread, or put the ticket in review if the run waits
        on the admin."""
        if ticket.customer_messages > proposal.customer_messages:
            logger.info("ticket_replanned", ticket_id=ticket.id, run_id=run_id)
            # A 409 here means someone resumed it first; the platform client lets it pass.
            self._platform.decide(
                run_id,
                "approve",
                HELPDESK,
                {"type": "customer_replied", "thread": ticket.thread()},
                comment="customer replied",
            )
            return ticket, self._platform.run(run_id)
        event = TicketEvent.AWAIT_REVIEW if proposal.waiting_on == "admin" else None
        return self._fire(ticket, event), run

    def _fire(self, ticket: Ticket, event: TicketEvent | None) -> Ticket:
        """Fire `event` when there is one and the ticket's status permits it."""
        if event is None or not TICKET_MACHINE.can_fire(event, ticket.status):
            return ticket
        now = self._clock.now()
        note = Message(Author.SYSTEM, "", NOTES[event], now) if event in NOTES else None
        return self._store.fire(ticket.id, event, ticket.status, now, note)
