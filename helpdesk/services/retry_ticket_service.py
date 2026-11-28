"""Retrying a ticket whose run failed."""

from core.clock import Clock
from helpdesk.dto.message_dto import Message
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.errors.no_run_error import NoRun
from helpdesk.machines.ticket_machine import TICKET_MACHINE
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets


class RetryTicket:
    """Replays a failed ticket's run from its checkpoint, then fires `retry`.

    The machine is asked first, so a ticket that is not failed is refused before the platform
    is called; the event fires only once the platform has accepted the replay.
    """

    def __init__(self, store: Tickets, platform: Platform, clock: Clock) -> None:
        """Take the store, the platform and the clock."""
        self._store = store
        self._platform = platform
        self._clock = clock

    def execute(self, ticket_id: str) -> None:
        """Replay the run, then fire `retry`."""
        ticket = self._store.get(ticket_id)
        TICKET_MACHINE.target(TicketEvent.RETRY, ticket.status)
        if ticket.run_id is None:
            raise NoRun(ticket_id)
        self._platform.replay(ticket.run_id)
        now = self._clock.now()
        note = Message(Author.SYSTEM, "", "Retrying.", now)
        self._store.fire(ticket_id, TicketEvent.RETRY, TicketStatus.FAILED, now, note)
