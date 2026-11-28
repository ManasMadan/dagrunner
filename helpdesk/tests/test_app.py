"""The helpdesk's routes and pages, over a real store and a fake dagrunner."""

import pytest
from fastapi.testclient import TestClient

from helpdesk import TicketStatus
from helpdesk.repositories.ticket_repository import TicketRepository
from helpdesk.tests.conftest import (
    JSON_OBJECT,
    FakePlatform,
    asking,
    deliver,
    proposal,
    sign_in,
    submit,
    tool_request,
    waiting,
)

ACK = {"kind": "acknowledgement", "resolution": None, "decided_by": None}
ACTION = {"tool": "issue_refund", "label": "refund", "outcome": "done", "reference": "d-1"}
DECLINED = ACTION | {"outcome": "declined", "reference": None}
NOTE = {"kind": "action", "body": None, "resolution": None}


def test_home_asks_for_a_name(http: TestClient) -> None:
    """The first page is a name form."""
    assert 'name="name"' in http.get("/").text


def test_the_tickets_page_needs_a_name(http: TestClient) -> None:
    """Without the cookie every customer page goes back to the name form."""
    for response in (
        http.get("/tickets"),
        http.get("/tickets/T-1001"),
        http.post("/tickets", data={"subject": "a", "description": "b"}),
    ):
        assert (response.status_code, response.headers["location"]) == (303, "/")


def test_signing_in_keeps_the_name_and_shows_the_form(http: TestClient) -> None:
    """The name comes back on the home page, and the tickets page shows the samples."""
    sign_in(http)
    assert 'value="ana"' in http.get("/").text
    page = http.get("/tickets").text
    assert "Contact support" in page
    assert "No tickets yet." in page
    assert "/tickets?sample=billing" in page


def test_a_name_outside_latin_1_survives_the_cookie(http: TestClient) -> None:
    """The name is percent-encoded in the cookie and shown as typed."""
    sign_in(http, "Zoë 李")
    assert "Signed in as <b>Zoë 李</b>" in http.get("/tickets").text


def test_a_sample_fills_the_form(http: TestClient) -> None:
    """A sample link fills the subject and description; an unknown one leaves them empty."""
    sign_in(http)
    assert 'value="How do I export my data?"' in http.get("/tickets?sample=question").text
    assert 'value=""' in http.get("/tickets?sample=nope").text


def test_submitting_starts_a_run_and_shows_the_ticket_received(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """The ticket is stored, submitted with its fields, and shown as received with a refresh."""
    sign_in(http)
    ticket_id = submit(http)
    assert ticket_id == "T-1001"
    assert platform.submitted == [
        (
            "T-1001",
            {
                "id": "T-1001",
                "customer": "ana",
                "subject": "Refund",
                "description": "Charged twice",
            },
        )
    ]
    assert store.get("T-1001").run_id == "run-T-1001"
    page = http.get("/tickets/T-1001").text
    assert "Received" in page
    assert "We're reading your ticket" in page
    assert 'http-equiv="refresh"' in page


def test_a_submit_dagrunner_refuses_leaves_the_ticket_failed(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """With dagrunner down the ticket is failed with a note, never left without a run."""
    platform.down = True
    sign_in(http)
    submit(http)
    ticket = store.get("T-1001")
    assert (ticket.status, ticket.run_id) == (TicketStatus.FAILED, None)
    assert ticket.messages[-1].body == "The ticket could not be started."
    assert "Something went wrong" in http.get("/tickets/T-1001").text


def test_another_customers_ticket_is_not_found(http: TestClient) -> None:
    """A customer sees only their own tickets."""
    sign_in(http)
    submit(http)
    sign_in(http, "bo")
    assert http.get("/tickets/T-1001").status_code == 404
    assert "No tickets yet." in http.get("/tickets").text


def test_a_waiting_run_puts_the_ticket_in_review(http: TestClient, platform: FakePlatform) -> None:
    """Reading the ticket syncs it from the run: the customer sees it waiting for the team,
    with a reply box and no reload."""
    waiting(http, platform)
    page = http.get("/tickets/T-1001").text
    assert "Waiting for our team" in page
    assert 'action="/tickets/T-1001/reply"' in page
    assert 'http-equiv="refresh"' not in page


def test_the_admin_queue_lists_tickets_by_tab(http: TestClient, platform: FakePlatform) -> None:
    """A tool pause is under Needs approval, the first tab, and a reply pause under Needs reply;
    the counts cover every tab; the list reloads only while a new ticket is being read."""
    asking(http, platform)
    page = http.get("/admin").text
    assert 'Needs approval<span class="n">1</span>' in page
    assert 'Needs reply<span class="n">0</span>' in page
    assert "/admin/tickets/T-1001?tab=approval" in page
    assert 'http-equiv="refresh"' not in page
    platform.payloads["run-T-1001"] = proposal()
    page = http.get("/admin?tab=review").text
    assert 'Needs reply<span class="n">1</span>' in page
    assert 'All<span class="n">1</span>' in page
    assert "/admin/tickets/T-1001?tab=review" in page
    assert "Nothing here." in http.get("/admin?tab=closed").text
    assert "Needs approval" in http.get("/admin?tab=nope").text
    submit(http)
    assert 'http-equiv="refresh"' in http.get("/admin?tab=all").text


def test_the_customer_sees_a_tool_pause_as_waiting_for_the_team(
    http: TestClient, platform: FakePlatform
) -> None:
    """The customer is not told about the approval, and can still reply."""
    asking(http, platform)
    page = http.get("/tickets/T-1001").text
    assert "Waiting for our team" in page
    assert 'action="/tickets/T-1001/reply"' in page


def test_a_failed_run_fails_the_ticket(http: TestClient, platform: FakePlatform) -> None:
    """The ticket follows its run to failed, and the run panel shows the error."""
    sign_in(http)
    submit(http)
    platform.states["run-T-1001"] = "failed"
    page = http.get("/admin/tickets/T-1001").text
    assert "Something went wrong" in page
    assert "boom" in page


def test_a_page_with_dagrunner_down_shows_the_stored_ticket(
    http: TestClient, platform: FakePlatform
) -> None:
    """Reading still works; the ticket is shown as stored, with no run panel."""
    sign_in(http)
    submit(http)
    platform.down = True
    page = http.get("/admin/tickets/T-1001").text
    assert "Received" in page
    assert "View run" not in page


def test_a_running_run_shows_its_current_node(http: TestClient, platform: FakePlatform) -> None:
    """The progress card and the run panel name the node that is running."""
    sign_in(http)
    submit(http)
    platform.states["run-T-1001"] = "running"
    page = http.get("/admin/tickets/T-1001").text
    assert "The assistant is working: classify" in page
    assert 'http-equiv="refresh"' in page


def test_an_unknown_admin_ticket_is_404(http: TestClient) -> None:
    """The not-found handler answers 404 with the message."""
    response = http.get("/admin/tickets/T-9")
    assert (response.status_code, response.text) == (404, "no ticket T-9")


def test_an_acknowledgement_delivery_lands_once(http: TestClient) -> None:
    """The first delivery is applied; the repeat is a duplicate of it."""
    sign_in(http)
    submit(http)
    code, first = deliver(
        http, "r:acknowledge", kind="acknowledgement", resolution=None, decided_by=None
    )
    assert (code, first["key"], first["duplicate"]) == (200, "r:acknowledge", False)
    code, again = deliver(
        http, "r:acknowledge", kind="acknowledgement", resolution=None, decided_by=None
    )
    assert (code, again) == (200, first | {"duplicate": True})
    page = http.get("/tickets/T-1001").text
    assert page.count("Assistant (automatic)") == 1


def test_a_reply_delivery_closes_the_ticket_as_the_admin(
    http: TestClient, platform: FakePlatform
) -> None:
    """An admin's reply is theirs, under their name, and closes the ticket with a note; the
    customer can no longer reply."""
    waiting(http, platform)
    deliver(http, "r:act:1", body="Refunded.")
    page = http.get("/tickets/T-1001").text
    assert "sam · Support team" in page
    assert "Closed" in page
    assert "Ticket closed." in page
    assert "/reply" not in page


@pytest.mark.parametrize(
    ("action", "note"),
    [(ACTION, "Refund issued, reference d-1."), (DECLINED, "Refund declined by sam.")],
)
def test_an_action_delivery_notes_the_outcome_and_keeps_the_status(
    http: TestClient,
    platform: FakePlatform,
    store: TicketRepository,
    action: dict[str, object],
    note: str,
) -> None:
    """A tool's outcome becomes a note on the thread, shown to the admin and the customer, and
    the ticket stays in Needs approval until the run's next pause."""
    asking(http, platform)
    http.get("/admin/tickets/T-1001")
    code, _ = deliver(http, "r:tool:1:issue_refund", action=action, **NOTE)
    assert code == 200
    ticket = store.get("T-1001")
    assert ticket.status == TicketStatus.AWAITING_APPROVAL
    assert [m.body for m in ticket.messages[1:]] == [note]
    assert f'<div class="msg system">{note}</div>' in http.get("/admin/tickets/T-1001").text


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"ticket_id": "T-9"}, 404),
        ({"resolution": None}, 422),
        ({"kind": "acknowledgement"}, 422),
        (ACK | {"body": None}, 422),
        (ACK | {"action": ACTION}, 422),
        ({"body": ""}, 422),
        ({"action": ACTION}, 422),
        (NOTE, 422),
        (NOTE | {"action": ACTION, "body": "Hi"}, 422),
        (NOTE | {"action": ACTION, "resolution": "open"}, 422),
        (NOTE | {"action": ACTION | {"reference": ""}}, 422),
        (NOTE | {"action": ACTION | {"reference": None}}, 422),
        (NOTE | {"action": DECLINED | {"reference": "d-1"}}, 422),
        (NOTE | {"action": ACTION | {"outcome": "maybe"}}, 422),
        ({"extra": 1}, 422),
    ],
)
def test_a_bad_delivery_is_refused(
    http: TestClient, fields: dict[str, object], status: int
) -> None:
    """An unknown ticket is 404; a body that breaks the contract is 422."""
    sign_in(http)
    submit(http)
    assert deliver(http, "r:send", **fields)[0] == status


def test_a_delivery_needs_a_key(http: TestClient) -> None:
    """A missing or empty Idempotency-Key is 422."""
    body = {
        "ticket_id": "T-1001",
        "kind": "reply",
        "body": "Hi",
        "resolution": "closed",
        "decided_by": None,
    }
    assert http.post("/deliveries", json=body).status_code == 422
    assert http.post("/deliveries", json=body, headers={"Idempotency-Key": ""}).status_code == 422


def test_a_reply_the_ticket_cannot_take_is_409(http: TestClient) -> None:
    """A second reply under a new key to a closed ticket conflicts."""
    sign_in(http)
    submit(http)
    deliver(http, "r1:send")
    assert deliver(http, "r2:send")[0] == 409


def test_the_json_view_shows_the_synced_ticket(http: TestClient, platform: FakePlatform) -> None:
    """`GET /api/tickets/{id}` answers the ticket in step with its run, with its thread."""
    waiting(http, platform)
    answer = JSON_OBJECT.validate_json(http.get("/api/tickets/T-1001").content)
    assert (answer["status"], answer["run_id"]) == ("awaiting_review", "run-T-1001")
    assert answer["messages"] == [
        {
            "author": "customer",
            "name": "ana",
            "body": "Refund\n\nCharged twice",
            "at": "2026-11-28T12:00:00Z",
        }
    ]
    assert answer["pause"] == proposal()
    assert http.get("/api/tickets/T-9").status_code == 404


def test_the_json_view_shows_a_tool_pause(http: TestClient, platform: FakePlatform) -> None:
    """The pause is passed on as the run asked with it, so a script reads its kind."""
    asking(http, platform)
    answer = JSON_OBJECT.validate_json(http.get("/api/tickets/T-1001").content)
    assert (answer["status"], answer["pause"]) == ("awaiting_approval", tool_request())


def test_the_json_view_has_no_pause_while_the_run_works(
    http: TestClient, platform: FakePlatform
) -> None:
    """A run that is not paused, or out of reach, gives no pause."""
    sign_in(http)
    submit(http)
    assert JSON_OBJECT.validate_json(http.get("/api/tickets/T-1001").content)["pause"] is None
    platform.down = True
    assert JSON_OBJECT.validate_json(http.get("/api/tickets/T-1001").content)["pause"] is None


def test_healthz(http: TestClient) -> None:
    assert http.get("/healthz").json() == {"status": "ok"}
