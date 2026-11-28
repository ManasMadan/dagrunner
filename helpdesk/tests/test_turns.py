"""One turn of a ticket's loop: the decision panel, each button's response and its refusals,
the customer's reply that makes the run plan again, and retrying or closing a failed ticket."""

import pytest
from fastapi.testclient import TestClient

from core.types import JsonObject
from helpdesk import Author, Message, TicketStatus
from helpdesk.repositories.ticket_repository import TicketRepository
from helpdesk.tests.conftest import (
    AT,
    DRAFT,
    FakePlatform,
    decide,
    deliver,
    pause,
    sign_in,
    submit,
    waiting,
)

RUN = "run-T-1001"


def thread(*replies: str) -> list[JsonObject]:
    """The thread the workflow is sent: the first message, then the customer's replies."""
    first: JsonObject = {"author": "customer", "body": "Refund\n\nCharged twice"}
    return [first, *({"author": "customer", "body": r} for r in replies)]


def test_the_panel_shows_the_action_its_buttons_and_the_draft(
    http: TestClient, platform: FakePlatform
) -> None:
    """With an action proposed the form has all seven buttons, named after the action's label,
    the action's arguments, the draft, the turn, and no reload."""
    waiting(http, platform)
    page = http.get("/admin/tickets/T-1001").text
    assert f"{DRAFT}</textarea>" in page
    assert 'name="turn" value="1"' in page
    assert "amount_usd" in page
    assert "49.0" in page
    assert "written for approving the refund" in page
    for do, text in [
        ("approve_close", "Approve refund and close"),
        ("approve", "Approve refund, keep open"),
        ("reject_close", "Reject refund and close"),
        ("reject", "Reject refund, keep open"),
        ("send", "Send message"),
        ("send_close", "Send and close"),
        ("close", "Close without reply"),
    ]:
        assert f'name="do" value="{do}">{text}</button>' in page
    assert '<button class="primary" name="do" value="approve">' in page
    assert 'http-equiv="refresh"' not in page
    assert 'class="high"' in page


def test_a_suggested_close_highlights_the_closing_buttons(
    http: TestClient, platform: FakePlatform
) -> None:
    """The page says why the assistant suggests closing and makes the closing buttons primary."""
    waiting(http, platform, action=None, suggest_close=True, close_reason="It is solved.")
    page = http.get("/admin/tickets/T-1001").text
    assert "The assistant suggests closing: It is solved." in page
    assert '<button class="primary" name="do" value="send_close">' in page
    assert 'value="approve"' not in page
    assert '<button class="" name="do" value="send">' in page


def test_with_no_action_only_the_reply_buttons_show(
    http: TestClient, platform: FakePlatform
) -> None:
    """No tool call means no action buttons; Send message is the primary one."""
    waiting(http, platform, action=None)
    page = http.get("/admin/tickets/T-1001").text
    assert 'value="reject"' not in page
    assert '<button class="primary" name="do" value="send">' in page


def test_a_proposal_waiting_on_the_customer_keeps_the_ticket_and_still_offers_a_close(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """An auto-answered ticket whose run waits on the customer stays answered; the admin can
    still write or close it."""
    sign_in(http)
    submit(http, "How do I export my data?", "CSV please")
    deliver(http, "r:act:0", resolution="answered", decided_by=None)
    pause(platform, "T-1001", waiting_on="customer", draft=None, action=None)
    page = http.get("/admin/tickets/T-1001").text
    assert store.get("T-1001").status == TicketStatus.ANSWERED
    assert "Waiting on the customer" in page
    assert "Assistant (automatic)" in page
    assert "Close without reply" in page
    assert "</textarea>" in page


@pytest.mark.parametrize(
    ("do", "reply", "action", "close"),
    [
        ("approve_close", "Refunded.", "approve", True),
        ("approve", "Refunded.", "approve", False),
        ("reject_close", "We can't refund this.", "reject", True),
        ("reject", "We can't refund this.", "reject", False),
        ("send", "Looking into it.", None, False),
        ("send_close", "Done.", None, True),
    ],
)
def test_each_button_approves_with_its_decision(
    http: TestClient,
    platform: FakePlatform,
    do: str,
    reply: str,
    action: str | None,
    close: bool,
) -> None:
    """Every button approves the run; the response carries the reply, the action decision,
    the close and the current thread, and the page goes back to the ticket."""
    waiting(http, platform)
    response = http.post(
        "/admin/tickets/T-1001/decision",
        data={"do": do, "reply": f" {reply} ", "admin": "sam", "turn": "1"},
    )
    assert (response.status_code, response.headers["location"]) == (303, "/admin/tickets/T-1001")
    assert platform.decisions == [
        (
            RUN,
            "approve",
            "sam",
            {
                "type": "decision",
                "thread": thread(),
                "reply": reply,
                "action": action,
                "close": close,
            },
        )
    ]
    page = http.get("/admin/tickets/T-1001").text
    assert "The assistant is working: ready" in page
    assert 'http-equiv="refresh"' in page
    assert "billing" in page


def test_the_thread_sent_leaves_out_the_acknowledgement_and_the_notes(
    http: TestClient, platform: FakePlatform
) -> None:
    """The workflow never added the acknowledgement or the helpdesk's notes to its own thread,
    so the helpdesk does not send them back; the assistant's answer and admin replies go in."""
    waiting(http, platform)
    ack = {"kind": "acknowledgement", "resolution": None, "decided_by": None, "body": "Got it"}
    deliver(http, "r:acknowledge", **ack)
    action = {"tool": "issue_refund", "label": "refund", "reference": "d-1"}
    deliver(http, "r:act:1", resolution="open", body="Refunded.", action=action)
    pause(platform, "T-1001")
    assert decide(http, "send") == 303
    sent = platform.decisions[0][3]
    assert sent is not None
    assert sent["thread"] == [*thread(), {"author": "admin", "body": "Refunded."}]


def test_a_blank_reply_sends_nothing_and_close_ignores_the_box(
    http: TestClient, platform: FakePlatform
) -> None:
    """A blank box is a null reply; Close without reply sends null whatever the box holds."""
    waiting(http, platform)
    assert decide(http, "send", "   ") == 303
    pause(platform, "T-1001")
    assert decide(http, "close", "unsent text") == 303
    assert [d[3] and d[3]["reply"] for d in platform.decisions] == [None, None]


def test_a_stale_turn_is_409_and_sends_the_page_back(
    http: TestClient, platform: FakePlatform
) -> None:
    """A click posted for an older proposal is refused with a reload to the ticket."""
    waiting(http, platform, turn=2)
    response = http.post(
        "/admin/tickets/T-1001/decision",
        data={"do": "send", "reply": "x", "admin": "sam", "turn": "1"},
    )
    assert response.status_code == 409
    assert "This ticket changed; here is the latest" in response.text
    assert 'content="1; url=/admin/tickets/T-1001"' in response.text
    assert platform.decisions == []


def test_a_run_that_is_not_paused_is_409(http: TestClient, platform: FakePlatform) -> None:
    """A second click after the run resumed is refused."""
    sign_in(http)
    submit(http)
    platform.states[RUN] = "running"
    assert decide(http, "send", "x") == 409


def test_a_customer_message_newer_than_the_proposal_is_409(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """The admin never answers a proposal that has not seen the customer's latest message."""
    waiting(http, platform)
    store.add_message("T-1001", Message(Author.CUSTOMER, "ana", "Any news?", AT))
    assert decide(http, "send", "x") == 409
    assert platform.decisions == []


def test_approving_with_no_action_proposed_is_422(http: TestClient, platform: FakePlatform) -> None:
    """There is nothing to approve or reject."""
    waiting(http, platform, action=None)
    assert decide(http, "approve", "x") == 422
    assert decide(http, "reject_close") == 422
    assert platform.decisions == []


def test_a_reject_that_sends_the_draft_unchanged_is_422(
    http: TestClient, platform: FakePlatform
) -> None:
    """The draft says the refund was issued, so a reject must edit or clear it first."""
    waiting(http, platform)
    response = http.post(
        "/admin/tickets/T-1001/decision",
        data={"do": "reject", "reply": f"{DRAFT}\n", "admin": "sam", "turn": "1"},
    )
    assert response.status_code == 422
    assert response.text == "The draft was written for an approved refund; edit it or clear it"
    assert platform.decisions == []


def test_a_reject_with_a_cleared_reply_sends_nothing(
    http: TestClient, platform: FakePlatform
) -> None:
    """Clearing the box is the way to reject without a message."""
    waiting(http, platform)
    assert decide(http, "reject", "") == 303
    assert platform.decisions[0][3] == {
        "type": "decision",
        "thread": thread(),
        "reply": None,
        "action": "reject",
        "close": False,
    }


def test_a_reject_of_a_proposal_with_no_draft_can_send_a_message(
    http: TestClient, platform: FakePlatform
) -> None:
    """With no draft there is nothing to send unchanged."""
    waiting(http, platform, draft=None)
    assert decide(http, "reject", "No refund, sorry.") == 303


def test_deciding_with_dagrunner_down_is_503(http: TestClient, platform: FakePlatform) -> None:
    """The admin is told dagrunner is unavailable."""
    waiting(http, platform)
    platform.down = True
    response = http.post(
        "/admin/tickets/T-1001/decision",
        data={"do": "send", "reply": "x", "admin": "sam", "turn": "1"},
    )
    assert response.status_code == 503
    assert "connection refused" in response.text


def test_deciding_a_ticket_with_no_run_is_409(http: TestClient, platform: FakePlatform) -> None:
    """A ticket whose submit failed has nothing to decide."""
    platform.down = True
    sign_in(http)
    submit(http)
    platform.down = False
    assert decide(http, "close") == 409


def test_a_customer_reply_resumes_the_waiting_run(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """The reply is stored and the paused run is resumed at once with the new thread, decided
    by the helpdesk."""
    waiting(http, platform)
    response = http.post("/tickets/T-1001/reply", data={"body": " Any news? "})
    assert (response.status_code, response.headers["location"]) == (303, "/tickets/T-1001")
    assert store.get("T-1001").messages[-1] == Message(Author.CUSTOMER, "ana", "Any news?", AT)
    assert platform.decisions == [
        (RUN, "approve", "helpdesk", {"type": "customer_replied", "thread": thread("Any news?")})
    ]
    assert platform.comments == ["customer replied"]


def test_a_reply_while_the_run_is_busy_is_seen_at_its_next_pause(
    http: TestClient, platform: FakePlatform
) -> None:
    """A reply that lands while the run works resumes nothing; when the run pauses with a
    proposal made from fewer customer messages, the next read resumes it."""
    sign_in(http)
    submit(http)
    platform.states[RUN] = "running"
    http.post("/tickets/T-1001/reply", data={"body": "Hello?"})
    assert platform.decisions == []
    pause(platform, "T-1001", customer_messages=1)
    page = http.get("/admin/tickets/T-1001").text
    assert platform.decisions == [
        (RUN, "approve", "helpdesk", {"type": "customer_replied", "thread": thread("Hello?")})
    ]
    assert "The assistant is working: ready" in page


def test_a_proposal_that_saw_every_message_is_not_resumed(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """A run in step with the thread waits for the admin."""
    waiting(http, platform)
    store.add_message("T-1001", Message(Author.CUSTOMER, "ana", "Hello?", AT))
    pause(platform, "T-1001", customer_messages=2)
    http.get("/admin/tickets/T-1001")
    assert platform.decisions == []
    assert store.get("T-1001").status == TicketStatus.AWAITING_REVIEW


def test_a_waiting_open_ticket_goes_back_to_review(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """A ticket waiting on the customer goes back to Needs reply when the run waits on the
    admin again."""
    sign_in(http)
    submit(http)
    deliver(http, "r:act:1", resolution="open")
    pause(platform, "T-1001", turn=2)
    http.get("/admin/tickets/T-1001")
    assert store.get("T-1001").status == TicketStatus.AWAITING_REVIEW


def test_a_rejected_run_closes_the_ticket(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """A reject sent through the platform's API still closes the ticket, with a note."""
    sign_in(http)
    submit(http)
    deliver(http, "r:act:1", resolution="open")
    platform.states[RUN] = "rejected"
    http.get("/tickets/T-1001")
    ticket = store.get("T-1001")
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.messages[-1].body == "This ticket was closed without a reply."


def test_a_reply_to_a_closed_ticket_is_409(http: TestClient, store: TicketRepository) -> None:
    """A finished ticket takes no more messages; the customer opens a new one."""
    sign_in(http)
    submit(http)
    deliver(http, "r:act:1")
    response = http.post("/tickets/T-1001/reply", data={"body": "One more thing"})
    assert response.status_code == 409
    assert response.text == "ticket T-1001 is closed; please open a new one"
    assert len(store.get("T-1001").messages) == 3


def test_a_reply_needs_the_customer_and_some_text(http: TestClient) -> None:
    """No name goes to the name form, another customer's ticket is 404, an empty body 422."""
    assert http.post("/tickets/T-1001/reply", data={"body": "x"}).headers["location"] == "/"
    sign_in(http)
    submit(http)
    assert http.post("/tickets/T-1001/reply", data={"body": ""}).status_code == 422
    sign_in(http, "bo")
    assert http.post("/tickets/T-1001/reply", data={"body": "x"}).status_code == 404


def failed(http: TestClient, platform: FakePlatform) -> None:
    """A ticket whose run failed, synced to failed."""
    sign_in(http)
    submit(http)
    platform.states[RUN] = "failed"
    http.get("/admin/tickets/T-1001")


def test_a_failed_ticket_offers_retry_and_close(http: TestClient, platform: FakePlatform) -> None:
    """The failed panel has the two ways out."""
    failed(http, platform)
    page = http.get("/admin/tickets/T-1001").text
    assert 'action="/admin/tickets/T-1001/retry"' in page
    assert 'formaction="/admin/tickets/T-1001/close"' in page
    assert 'http-equiv="refresh"' not in page


def test_retry_replays_the_run_and_receives_the_ticket_again(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """The platform replays the run first; then the ticket is received, with a note."""
    failed(http, platform)
    response = http.post("/admin/tickets/T-1001/retry")
    assert (response.status_code, response.headers["location"]) == (303, "/admin/tickets/T-1001")
    assert platform.replays == [RUN]
    ticket = store.get("T-1001")
    assert (ticket.status, ticket.messages[-1].body) == (TicketStatus.RECEIVED, "Retrying.")


def test_a_retry_the_platform_refuses_leaves_the_ticket_failed(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """With dagrunner down the retry is 503 and the ticket stays failed."""
    failed(http, platform)
    platform.down = True
    assert http.post("/admin/tickets/T-1001/retry").status_code == 503
    assert store.get("T-1001").status == TicketStatus.FAILED


def test_only_a_failed_ticket_with_a_run_can_be_retried(
    http: TestClient, platform: FakePlatform
) -> None:
    """A live ticket is 409 before the platform is called; a failed one with no run is 409."""
    sign_in(http)
    submit(http)
    assert http.post("/admin/tickets/T-1001/retry").status_code == 409
    platform.down = True
    submit(http)
    assert http.post("/admin/tickets/T-1002/retry").status_code == 409
    assert platform.replays == []


def test_closing_a_failed_ticket_leaves_its_run_alone(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """Close moves a failed ticket to closed with a note; a live ticket cannot be closed here."""
    failed(http, platform)
    assert http.post("/admin/tickets/T-1001/close").status_code == 303
    ticket = store.get("T-1001")
    assert (ticket.status, ticket.messages[-1].body) == (TicketStatus.CLOSED, "Ticket closed.")
    assert platform.replays == []
    submit(http)
    assert http.post("/admin/tickets/T-1002/close").status_code == 409
