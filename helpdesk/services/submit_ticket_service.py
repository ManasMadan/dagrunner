"""Taking a new ticket and starting its run."""

from core.clock import Clock
from core.logging import setup_logger
from core.types import JsonObject
from helpdesk.dto.message_dto import Message
from helpdesk.dto.ticket_dto import Ticket
from helpdesk.enums.author import Author
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus
from helpdesk.errors.platform_unavailable_error import PlatformUnavailable
from helpdesk.protocols.platform_protocol import Platform
from helpdesk.protocols.tickets_protocol import Tickets

logger = setup_logger(__name__)


class SubmitTicket:
    """Stores a ticket, then submits it as a `helpdesk` run.

    The ticket is committed before the run starts, so the workflow's acknowledgement always
    finds it. A submit dagrunner refuses, or cannot be reached for, leaves the ticket `failed`
    with a note, so it never sits in `received` with no run behind it.
    """

    def __init__(self, store: Tickets, platform: Platform, clock: Clock) -> None:
        """Take the store, the platform and the clock."""
        self._store = store
        self._platform = platform
        self._clock = clock

    def execute(self, customer: str, subject: str, description: str) -> Ticket:
        """Store the ticket and start its run; return the ticket."""
        ticket = self._store.create(customer, subject, description, self._clock.now())
        fields: JsonObject = {
            "id": ticket.id,
            "customer": customer,
            "subject": subject,
            "description": description,
        }
        try:
            run_id = self._platform.submit(ticket.id, fields)
        except PlatformUnavailable as error:
            logger.warning("ticket_submit_failed", ticket_id=ticket.id, error=error.message)
            note = Message(Author.SYSTEM, "", "The ticket could not be started.", self._clock.now())
            return self._store.fire(
                ticket.id, TicketEvent.FAIL, TicketStatus.RECEIVED, self._clock.now(), note
            )
        logger.info("ticket_submitted", ticket_id=ticket.id, run_id=run_id)
        return self._store.set_run(ticket.id, run_id, self._clock.now())
