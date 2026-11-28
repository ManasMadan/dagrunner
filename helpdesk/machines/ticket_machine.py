"""The ticket machine: the statuses a ticket moves through and the events that move it."""

from core.statemachine import StateMachine, Transition
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus

_IN_FLIGHT = frozenset({TicketStatus.RECEIVED, TicketStatus.AWAITING_REVIEW})
_REPLIED = frozenset({TicketStatus.ANSWERED, TicketStatus.OPEN})

TICKET_MACHINE = StateMachine[TicketStatus, TicketEvent](
    "ticket",
    TicketStatus.RECEIVED,
    [
        Transition(
            TicketEvent.AWAIT_REVIEW,
            frozenset({TicketStatus.RECEIVED}),
            TicketStatus.AWAITING_REVIEW,
        ),
        Transition(TicketEvent.DELIVER_ANSWERED, _IN_FLIGHT, TicketStatus.ANSWERED),
        Transition(TicketEvent.DELIVER_OPEN, _IN_FLIGHT, TicketStatus.OPEN),
        Transition(TicketEvent.DELIVER_CLOSED, _IN_FLIGHT, TicketStatus.CLOSED),
        # A ticket nobody opened while its run waited is still `received` when the reject lands.
        Transition(TicketEvent.REJECT, _IN_FLIGHT, TicketStatus.CLOSED),
        Transition(TicketEvent.ADMIN_REPLY, _REPLIED, TicketStatus.OPEN),
        Transition(TicketEvent.CLOSE, _REPLIED, TicketStatus.CLOSED),
        Transition(TicketEvent.FAIL, _IN_FLIGHT, TicketStatus.FAILED),
    ],
)
