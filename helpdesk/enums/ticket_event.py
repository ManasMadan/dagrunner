"""The named events that move a ticket from one status to another."""

from enum import StrEnum


class TicketEvent(StrEnum):
    """The events of the ticket machine.

    A delivered reply is one event per resolution (`deliver_answered`, `deliver_open`,
    `deliver_closed`), because from one status an event always leads to exactly one place.
    Submitting is not an event: a ticket is created in `received`, as a run is created queued.
    A customer's reply is not one either: it adds a message, and the run's next pause moves the
    status.
    """

    AWAIT_APPROVAL = "await_approval"
    AWAIT_REVIEW = "await_review"
    DELIVER_ANSWERED = "deliver_answered"
    DELIVER_OPEN = "deliver_open"
    DELIVER_CLOSED = "deliver_closed"
    REJECT = "reject"
    FAIL = "fail"
    RETRY = "retry"
    CLOSE_FAILED = "close_failed"
