import pytest

from core.statemachine import InvalidTransition
from helpdesk import TICKET_MACHINE, TicketEvent, TicketStatus

S = TicketStatus
E = TicketEvent
PERMITTED = {
    (E.AWAIT_REVIEW, S.RECEIVED): S.AWAITING_REVIEW,
    (E.DELIVER_ANSWERED, S.RECEIVED): S.ANSWERED,
    (E.DELIVER_ANSWERED, S.AWAITING_REVIEW): S.ANSWERED,
    (E.DELIVER_OPEN, S.RECEIVED): S.OPEN,
    (E.DELIVER_OPEN, S.AWAITING_REVIEW): S.OPEN,
    (E.DELIVER_CLOSED, S.RECEIVED): S.CLOSED,
    (E.DELIVER_CLOSED, S.AWAITING_REVIEW): S.CLOSED,
    (E.REJECT, S.RECEIVED): S.CLOSED,
    (E.REJECT, S.AWAITING_REVIEW): S.CLOSED,
    (E.ADMIN_REPLY, S.ANSWERED): S.OPEN,
    (E.ADMIN_REPLY, S.OPEN): S.OPEN,
    (E.CLOSE, S.ANSWERED): S.CLOSED,
    (E.CLOSE, S.OPEN): S.CLOSED,
    (E.FAIL, S.RECEIVED): S.FAILED,
    (E.FAIL, S.AWAITING_REVIEW): S.FAILED,
}


def test_a_ticket_starts_received_and_ends_closed_or_failed() -> None:
    """New tickets are received; closed and failed are the only final statuses."""
    assert TICKET_MACHINE.initial == S.RECEIVED
    assert TICKET_MACHINE.final_states == {S.CLOSED, S.FAILED}


@pytest.mark.parametrize(("event", "status"), list(PERMITTED))
def test_each_permitted_event_leads_where_the_table_says(event: E, status: S) -> None:
    """Every row of the status table leads to its target."""
    assert TICKET_MACHINE.target(event, status) == PERMITTED[event, status]


@pytest.mark.parametrize(
    ("event", "status"), [(e, s) for e in E for s in S if (e, s) not in PERMITTED]
)
def test_every_other_event_is_refused(event: E, status: S) -> None:
    """An event from a status it may not fire from raises InvalidTransition."""
    with pytest.raises(InvalidTransition):
        TICKET_MACHINE.target(event, status)
