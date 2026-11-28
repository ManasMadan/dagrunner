import pytest

from core.statemachine import InvalidTransition
from helpdesk import TICKET_MACHINE, TicketEvent, TicketStatus

S = TicketStatus
E = TicketEvent
LIVE = (S.RECEIVED, S.AWAITING_APPROVAL, S.AWAITING_REVIEW, S.ANSWERED, S.OPEN)
PERMITTED = {
    **{(E.AWAIT_APPROVAL, s): S.AWAITING_APPROVAL for s in LIVE if s != S.AWAITING_APPROVAL},
    **{(E.AWAIT_REVIEW, s): S.AWAITING_REVIEW for s in LIVE if s != S.AWAITING_REVIEW},
    (E.DELIVER_ANSWERED, S.RECEIVED): S.ANSWERED,
    **{(E.DELIVER_OPEN, s): S.OPEN for s in LIVE},
    **{(E.DELIVER_CLOSED, s): S.CLOSED for s in LIVE},
    **{(E.REJECT, s): S.CLOSED for s in LIVE},
    **{(E.FAIL, s): S.FAILED for s in LIVE},
    (E.RETRY, S.FAILED): S.RECEIVED,
    (E.CLOSE_FAILED, S.FAILED): S.CLOSED,
}


def test_a_ticket_starts_received_and_ends_closed() -> None:
    """New tickets are received; closed is the only final status, since a failed one can be
    retried or closed."""
    assert TICKET_MACHINE.initial == S.RECEIVED
    assert TICKET_MACHINE.final_states == {S.CLOSED}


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
