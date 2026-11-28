"""One turn of a ticket's loop: the tool card and the reply card, each button's response, every
refusal shown on the ticket page, the customer's reply that makes the run plan again at either
pause, and retrying or closing a failed ticket."""

import pytest
from fastapi.testclient import TestClient

from core.types import JsonObject
from helpdesk import Author, Message, TicketStatus
from helpdesk.repositories.ticket_repository import TicketRepository
from helpdesk.tests.conftest import (
    AT,
    DRAFT,
    FakePlatform,
    asking,
    decide,
    deliver,
    pause,
    sign_in,
    submit,
    tool_request,
    waiting,
)

RUN = "run-T-1001"
DECISION = "/admin/tickets/T-1001/decision"


def thread(*replies: str) -> list[JsonObject]:
    """The thread the workflow is sent: the first message, then the customer's replies."""
    first: JsonObject = {"author": "customer", "body": "Refund\n\nCharged twice"}
    return [first, *({"author": "customer", "body": r} for r in replies)]


def click(http: TestClient, **fields: str) -> tuple[int, str]:
    """Post the decision form with these fields over a valid click on turn 1; return the status
    and where a redirect goes, or else the page."""
    data = {"do": "send", "reply": "", "admin": "sam", "turn": "1", "tool": ""} | fields
    response = http.post(DECISION, data=data)
    return response.status_code, response.headers.get("location", response.text)


def assert_refused(response: tuple[int, str], status: int, reason: str) -> str:
    """The refusal is the ticket's page, under `status`, with the reason in a banner and no
    reload; return the page."""
    assert response[0] == status
    page = response[1]
    assert f"<b>Not done: {reason}.</b>" in page
    assert '<a href="/admin/tickets/T-1001"><u>Reload the ticket</u></a>' in page
    assert '<h3 style="margin:0;flex:1">Refund</h3>' in page
    assert 'http-equiv="refresh"' not in page
    return page


def test_the_tool_card_shows_the_action_its_arguments_and_two_buttons(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """A tool pause puts the ticket in Needs approval; the card names the action from its
    label, lists the arguments, posts the turn and the tool, and has no reply box."""
    asking(http, platform)
    page = http.get("/admin/tickets/T-1001").text
    assert store.get("T-1001").status == TicketStatus.AWAITING_APPROVAL
    assert "The assistant wants to issue a refund" in page
    assert "<dt>amount_usd</dt><dd>49.0</dd>" in page
    assert 'name="turn" value="1"' in page
    assert 'name="tool" value="issue_refund"' in page
    assert '<button class="primary" name="do" value="approve_tool">Approve refund</button>' in page
    assert '<button class="danger" name="do" value="reject_tool">Reject refund</button>' in page
    assert "<textarea" not in page
    assert 'value="send"' not in page
    assert 'http-equiv="refresh"' not in page
    assert 'class="high"' in page


def test_a_null_argument_shows_as_a_dash(http: TestClient, platform: FakePlatform) -> None:
    """An argument the assistant left empty is shown as a dash."""
    asking(http, platform, label="password reset", tool="reset_password", args={"email": None})
    page = http.get("/admin/tickets/T-1001").text
    assert "The assistant wants to issue a password reset" in page
    assert "<dt>email</dt><dd>\u2013</dd>" in page


@pytest.mark.parametrize(("do", "approve"), [("approve_tool", True), ("reject_tool", False)])
def test_the_tool_buttons_send_a_tool_decision(
    http: TestClient, platform: FakePlatform, do: str, approve: bool
) -> None:
    """Approve and reject both approve the run at the platform, with only the tool decision in
    the response, and go back to the ticket."""
    asking(http, platform)
    assert click(http, do=do, tool="issue_refund", reply="ignored") == (
        303,
        "/admin/tickets/T-1001",
    )
    assert platform.decisions == [
        (RUN, "approve", "sam", {"type": "tool_decision", "approve": approve})
    ]


def test_the_reply_card_shows_the_draft_and_its_three_buttons(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """A reply pause waiting on the admin puts the ticket in Needs reply, with the draft in the
    box and Send message as the primary button."""
    waiting(http, platform)
    page = http.get("/admin/tickets/T-1001").text
    assert store.get("T-1001").status == TicketStatus.AWAITING_REVIEW
    assert f"{DRAFT}</textarea>" in page
    assert 'name="turn" value="1"' in page
    assert '<button class="primary" name="do" value="send">Send message</button>' in page
    assert '<button class="" name="do" value="send_close">Send and close</button>' in page
    assert '<button name="do" value="close">Close without reply</button>' in page
    assert "approve_tool" not in page
    assert 'http-equiv="refresh"' not in page


def test_a_suggested_close_highlights_send_and_close(
    http: TestClient, platform: FakePlatform
) -> None:
    """The page says why the assistant suggests closing and makes Send and close primary."""
    waiting(http, platform, suggest_close=True, close_reason="It is solved.")
    page = http.get("/admin/tickets/T-1001").text
    assert "The assistant suggests closing: It is solved." in page
    assert '<button class="primary" name="do" value="send_close">' in page
    assert '<button class="" name="do" value="send">' in page


def test_a_proposal_waiting_on_the_customer_keeps_the_ticket_and_still_offers_a_close(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """An auto-answered ticket whose run waits on the customer stays answered; the admin can
    still write or close it."""
    sign_in(http)
    submit(http, "How do I export my data?", "CSV please")
    deliver(http, "r:act:0", resolution="answered", decided_by=None)
    pause(platform, "T-1001", waiting_on="customer", draft=None)
    page = http.get("/admin/tickets/T-1001").text
    assert store.get("T-1001").status == TicketStatus.ANSWERED
    assert "Waiting on the customer" in page
    assert "Assistant (automatic)" in page
    assert "Close without reply" in page
    assert "></textarea>" in page


@pytest.mark.parametrize(
    ("do", "reply", "sent", "close"),
    [
        ("send", " Looking into it. ", "Looking into it.", False),
        ("send_close", "Done.", "Done.", True),
        ("send", "   ", None, False),
        ("close", "unsent text", None, True),
    ],
)
def test_each_reply_button_sends_its_decision(
    http: TestClient,
    platform: FakePlatform,
    do: str,
    reply: str,
    sent: str | None,
    close: bool,
) -> None:
    """Every reply button approves the run with the reply (null when blank, and always null for
    Close without reply), the close and the current thread; the page then shows the run
    working."""
    waiting(http, platform)
    assert click(http, do=do, reply=reply) == (303, "/admin/tickets/T-1001")
    assert platform.decisions == [
        (
            RUN,
            "approve",
            "sam",
            {"type": "decision", "thread": thread(), "reply": sent, "close": close},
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
    action = {"tool": "issue_refund", "label": "refund", "outcome": "done", "reference": "d-1"}
    deliver(http, "r:tool:1:issue_refund", kind="action", body=None, resolution=None, action=action)
    deliver(http, "r:act:1", resolution="open", body="Refunded.")
    pause(platform, "T-1001")
    assert decide(http, "send") == 303
    sent = platform.decisions[0][3]
    assert sent is not None
    assert sent["thread"] == [*thread(), {"author": "admin", "body": "Refunded."}]


def test_a_stale_turn_shows_the_latest_with_what_was_typed(
    http: TestClient, platform: FakePlatform
) -> None:
    """A click for an older turn is refused on the ticket's page, which shows the latest turn
    with the reply and name as typed."""
    waiting(http, platform, turn=2)
    response = click(http, reply="My own words", admin="kim", turn="1")
    page = assert_refused(response, 409, "This ticket changed; here is the latest")
    assert 'name="turn" value="2"' in page
    assert "My own words</textarea>" in page
    assert 'value="kim"' in page
    assert platform.decisions == []


def test_a_run_that_is_not_paused_is_refused(http: TestClient, platform: FakePlatform) -> None:
    """A second click after the run resumed is refused, and the text is kept, since there is no
    reply box to put it in."""
    sign_in(http)
    submit(http)
    platform.states[RUN] = "running"
    page = assert_refused(
        click(http, reply="Still here"), 409, "This ticket changed; here is the latest"
    )
    assert '<textarea id="kept" readonly>Still here</textarea>' in page


def test_a_customer_message_newer_than_the_pause_is_refused(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """The admin never answers a pause that has not seen the customer's latest message."""
    waiting(http, platform)
    store.add_message("T-1001", Message(Author.CUSTOMER, "ana", "Any news?", AT))
    assert_refused(click(http, reply="x"), 409, "This ticket changed; here is the latest")
    # Drawing the page resumes the run with the customer's message; the admin's click is not sent.
    assert [d[2] for d in platform.decisions] == ["helpdesk"]


@pytest.mark.parametrize(
    "fields",
    [
        {"do": "send", "tool": ""},
        {"do": "close", "tool": ""},
        {"do": "approve_tool", "tool": "reset_password"},
        {"do": "reject_tool", "tool": ""},
    ],
)
def test_a_click_for_another_card_or_tool_is_refused_at_a_tool_pause(
    http: TestClient, platform: FakePlatform, fields: dict[str, str]
) -> None:
    """At a tool pause only the tool card's buttons for the same tool count."""
    asking(http, platform)
    assert_refused(click(http, **fields), 409, "This ticket changed; here is the latest")
    assert platform.decisions == []


def test_a_tool_button_at_the_reply_pause_is_refused(
    http: TestClient, platform: FakePlatform
) -> None:
    """A tool card left open after the tool was decided cannot approve it again."""
    waiting(http, platform)
    response = click(http, do="approve_tool", tool="issue_refund")
    assert_refused(response, 409, "This ticket changed; here is the latest")
    assert platform.decisions == []


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"admin": ""}, "Enter your name before you click"),
        ({"admin": "   "}, "Enter your name before you click"),
        ({"admin": "x" * 61}, "Your name can be at most 60 characters"),
        ({"reply": "x" * 2001}, "The reply can be at most 2000 characters"),
        ({"turn": ""}, "That click was not understood; try again"),
        ({"turn": "-1"}, "That click was not understood; try again"),
        ({"turn": "\u00b2"}, "That click was not understood; try again"),
        ({"do": "approve"}, "That click was not understood; try again"),
    ],
)
def test_a_field_the_helpdesk_cannot_take_is_refused_on_the_page(
    http: TestClient, platform: FakePlatform, fields: dict[str, str], reason: str
) -> None:
    """A bad field is checked by the helpdesk, not answered as bare JSON: the ticket's page
    says what is wrong and keeps the reply."""
    waiting(http, platform)
    page = assert_refused(click(http, **({"reply": "Kept"} | fields)), 422, reason)
    if "reply" not in fields:
        assert "Kept</textarea>" in page
    assert platform.decisions == []


def test_a_click_with_no_fields_at_all_is_refused_on_the_page(
    http: TestClient, platform: FakePlatform
) -> None:
    """An empty post still gets the page."""
    waiting(http, platform)
    response = http.post(DECISION)
    assert_refused((response.status_code, response.text), 422, "Enter your name before you click")


def test_a_platform_that_refuses_the_decision_keeps_the_reply(
    http: TestClient, platform: FakePlatform
) -> None:
    """dagrunner reads the run but refuses the approval: the page says so, the card is still
    there and the box holds what was typed."""
    waiting(http, platform)
    platform.refuse = True
    response = click(http, reply="Edited reply")
    page = assert_refused(response, 503, "dagrunner refused the approval: 422")
    assert "Edited reply</textarea>" in page
    assert platform.decisions == []


def test_deciding_with_dagrunner_down_keeps_the_reply(
    http: TestClient, platform: FakePlatform
) -> None:
    """With dagrunner out of reach there is no card to draw, so the typed reply is shown, read
    only, under the reason."""
    waiting(http, platform)
    platform.down = True
    page = assert_refused(click(http, reply="Edited reply"), 503, "connection refused")
    assert '<textarea id="kept" readonly>Edited reply</textarea>' in page


def test_deciding_a_ticket_with_no_run_is_refused(http: TestClient, platform: FakePlatform) -> None:
    """A ticket whose submit failed has nothing to decide."""
    platform.down = True
    sign_in(http)
    submit(http)
    platform.down = False
    assert_refused(click(http, do="close"), 409, "ticket T-1001 has no run")


def test_deciding_an_unknown_ticket_is_404(http: TestClient) -> None:
    """There is no page to show a refusal on."""
    assert click(http)[0] == 404


def test_the_refusal_page_never_reloads_while_the_run_works(
    http: TestClient, platform: FakePlatform
) -> None:
    """A run that is working would reload the page, which would post to the decision again;
    a refusal page never reloads."""
    sign_in(http)
    submit(http)
    platform.states[RUN] = "running"
    response = click(http, admin="")
    assert_refused(response, 422, "Enter your name before you click")


def test_a_customer_reply_at_the_tool_pause_resumes_the_run(
    http: TestClient, platform: FakePlatform
) -> None:
    """At a tool pause the reply resumes the run too, so the tool does not run and the run
    plans again."""
    asking(http, platform)
    http.post("/tickets/T-1001/reply", data={"body": "Actually, never mind"})
    assert platform.decisions == [
        (
            RUN,
            "approve",
            "helpdesk",
            {"type": "customer_replied", "thread": thread("Actually, never mind")},
        )
    ]


def test_a_ticket_moves_from_approval_to_review_when_the_reply_pause_comes(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """After the tool decision the run pauses for the reply, and the ticket follows to Needs
    reply; an open ticket whose run asks for a tool goes to Needs approval."""
    asking(http, platform)
    http.get("/admin/tickets/T-1001")
    pause(platform, "T-1001")
    http.get("/admin/tickets/T-1001")
    assert store.get("T-1001").status == TicketStatus.AWAITING_REVIEW
    deliver(http, "r:act:1", resolution="open")
    platform.payloads[RUN] = tool_request(turn=2)
    http.get("/admin/tickets/T-1001")
    assert store.get("T-1001").status == TicketStatus.AWAITING_APPROVAL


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
    response = http.post("/admin/tickets/T-1001/retry")
    assert_refused((response.status_code, response.text), 503, "connection refused")
    assert store.get("T-1001").status == TicketStatus.FAILED


def test_only_a_failed_ticket_with_a_run_can_be_retried(
    http: TestClient, platform: FakePlatform
) -> None:
    """A live ticket is 409 before the platform is called; a failed one with no run is 409."""
    sign_in(http)
    submit(http)
    response = http.post("/admin/tickets/T-1001/retry")
    assert_refused(
        (response.status_code, response.text), 409, "This ticket changed; here is the latest"
    )
    platform.down = True
    submit(http)
    response = http.post("/admin/tickets/T-1002/retry")
    assert response.status_code == 409
    assert "<b>Not done: ticket T-1002 has no run.</b>" in response.text
    assert '<a href="/admin/tickets/T-1002">' in response.text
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
    platform.states["run-T-1002"] = "running"
    submit(http)
    response = http.post("/admin/tickets/T-1002/close")
    assert response.status_code == 409
    assert "<b>Not done: This ticket changed; here is the latest.</b>" in response.text
