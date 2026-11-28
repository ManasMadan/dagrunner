"""The ticket machine: the statuses a ticket moves through and the events that move it."""

from core.statemachine import StateMachine, Transition
from helpdesk.enums.ticket_event import TicketEvent
from helpdesk.enums.ticket_status import TicketStatus

# The statuses of a ticket whose run is still going: the ones a customer can reply to and a
# page syncs from the run.
LIVE = frozenset(
    {
        TicketStatus.RECEIVED,
        TicketStatus.AWAITING_APPROVAL,
        TicketStatus.AWAITING_REVIEW,
        TicketStatus.ANSWERED,
        TicketStatus.OPEN,
    }
)

TICKET_MACHINE = StateMachine[TicketStatus, TicketEvent](
    "ticket",
    TicketStatus.RECEIVED,
    [
        # A tool call waits on the admin; a re-plan can reach one from any live status.
        Transition(
            TicketEvent.AWAIT_APPROVAL,
            LIVE - {TicketStatus.AWAITING_APPROVAL},
            TicketStatus.AWAITING_APPROVAL,
        ),
        Transition(
            TicketEvent.AWAIT_REVIEW,
            LIVE - {TicketStatus.AWAITING_REVIEW},
            TicketStatus.AWAITING_REVIEW,
        ),
        # Only the first turn can be the assistant's own answer, so only a new ticket takes it.
        Transition(
            TicketEvent.DELIVER_ANSWERED, frozenset({TicketStatus.RECEIVED}), TicketStatus.ANSWERED
        ),
        Transition(TicketEvent.DELIVER_OPEN, LIVE, TicketStatus.OPEN),
        Transition(TicketEvent.DELIVER_CLOSED, LIVE, TicketStatus.CLOSED),
        # The helpdesk never rejects now; a reject sent through the platform's API still closes.
        Transition(TicketEvent.REJECT, LIVE, TicketStatus.CLOSED),
        Transition(TicketEvent.FAIL, LIVE, TicketStatus.FAILED),
        Transition(TicketEvent.RETRY, frozenset({TicketStatus.FAILED}), TicketStatus.RECEIVED),
        Transition(TicketEvent.CLOSE_FAILED, frozenset({TicketStatus.FAILED}), TicketStatus.CLOSED),
    ],
)
