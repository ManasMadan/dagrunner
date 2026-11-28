"""Where a ticket is in its life."""

from enum import StrEnum


class TicketStatus(StrEnum):
    """Where a ticket is in its life. Only the ticket machine decides how one leads to another."""

    RECEIVED = "received"
    AWAITING_APPROVAL = "awaiting_approval"
    AWAITING_REVIEW = "awaiting_review"
    ANSWERED = "answered"
    OPEN = "open"
    CLOSED = "closed"
    FAILED = "failed"
