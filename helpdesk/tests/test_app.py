"""The helpdesk's routes and pages, over a real store and a fake dagrunner."""

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from core.types import JsonObject
from helpdesk import TicketStatus
from helpdesk.helpdesk_module import create_app
from helpdesk.repositories.ticket_repository import TicketRepository
from helpdesk.tests.conftest import FakePlatform, FixedClock

JSON_OBJECT = TypeAdapter(dict[str, object])
REVIEW: JsonObject = {
    "draft": "We will refund you.",
    "classification": {"category": "billing", "severity": "high"},
}


@pytest.fixture
def http(store: TicketRepository, platform: FakePlatform) -> TestClient:
    """A browser on the app, not signed in yet; redirects are not followed."""
    return TestClient(create_app(store, platform, FixedClock()), follow_redirects=False)


def sign_in(http: TestClient, name: str = "ana") -> None:
    """Sign in as `name`."""
    response = http.post("/", data={"name": name})
    assert (response.status_code, response.headers["location"]) == (303, "/tickets")


def submit(http: TestClient, subject: str = "Refund", description: str = "Charged twice") -> str:
    """Submit a ticket as the signed-in customer and return its ID."""
    response = http.post("/tickets", data={"subject": subject, "description": description})
    assert response.status_code == 303
    return response.headers["location"].removeprefix("/tickets/")


def deliver(http: TestClient, key: str, **fields: object) -> tuple[int, dict[str, object]]:
    """Post a delivery with this key; return status and JSON."""
    body = {
        "ticket_id": "T-1001",
        "kind": "reply",
        "body": "Hi",
        "resolution": "closed",
        "decided_by": "sam",
    } | fields
    response = http.post("/deliveries", json=body, headers={"Idempotency-Key": key})
    # An error the app's handlers answer is plain text, not JSON.
    if response.headers["content-type"] != "application/json":
        return response.status_code, {"error": response.text}
    return response.status_code, JSON_OBJECT.validate_json(response.content)


def waiting(http: TestClient, platform: FakePlatform) -> str:
    """A billing ticket whose run waits for review."""
    sign_in(http)
    ticket_id = submit(http)
    platform.states[f"run-{ticket_id}"] = "awaiting_approval"
    platform.payloads[f"run-{ticket_id}"] = REVIEW
    return ticket_id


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
    """Reading the ticket syncs it from the run: the customer sees it being reviewed."""
    waiting(http, platform)
    page = http.get("/tickets/T-1001").text
    assert "Being reviewed" in page


def test_the_admin_queue_lists_tickets_by_tab(http: TestClient, platform: FakePlatform) -> None:
    """The review tab holds the waiting ticket; the counts cover every tab."""
    waiting(http, platform)
    page = http.get("/admin").text
    assert 'Needs review<span class="n">1</span>' in page
    assert 'All<span class="n">1</span>' in page
    assert "/admin/tickets/T-1001?tab=review" in page
    assert 'http-equiv="refresh"' in page
    assert "Nothing here." in http.get("/admin?tab=closed").text
    assert "Needs review" in http.get("/admin?tab=nope").text


def test_the_admin_ticket_shows_the_draft_and_the_three_outcomes(
    http: TestClient, platform: FakePlatform
) -> None:
    """The review card has the editable draft, the classification and no refresh."""
    waiting(http, platform)
    page = http.get("/admin/tickets/T-1001").text
    assert "We will refund you.</textarea>" in page
    assert "billing" in page
    assert 'class="high"' in page
    for outcome in ("closed", "open", "reject"):
        assert f'name="outcome" value="{outcome}"' in page
    assert 'http-equiv="refresh"' not in page
    assert "View run run-T-10" in page


def test_send_and_close_approves_with_the_edited_reply(
    http: TestClient, platform: FakePlatform
) -> None:
    """The approval carries the edited reply and the resolution; the page then waits for send."""
    waiting(http, platform)
    response = http.post(
        "/admin/tickets/T-1001/decision",
        data={"outcome": "closed", "reply": " Refunded. ", "admin": "sam"},
    )
    assert (response.status_code, response.headers["location"]) == (303, "/admin/tickets/T-1001")
    assert platform.decisions == [
        ("run-T-1001", "approve", "sam", {"reply": "Refunded.", "resolution": "closed"})
    ]
    page = http.get("/admin/tickets/T-1001").text
    assert "The workflow is running: ready" in page
    assert "billing" in page
    assert "Refunded." in page
    assert 'http-equiv="refresh"' in page


def test_reject_closes_the_ticket_with_no_reply(
    http: TestClient, platform: FakePlatform, store: TicketRepository
) -> None:
    """A rejection reaches the run; the next read closes the ticket with a note."""
    waiting(http, platform)
    http.get("/tickets/T-1001")
    http.post("/admin/tickets/T-1001/decision", data={"outcome": "reject", "admin": "sam"})
    assert platform.decisions == [("run-T-1001", "reject", "sam", None)]
    http.get("/admin/tickets/T-1001")
    ticket = store.get("T-1001")
    assert ticket.status == TicketStatus.CLOSED
    assert ticket.messages[-1].body == "This ticket was closed without a reply."


def test_a_send_with_an_empty_reply_is_refused(http: TestClient, platform: FakePlatform) -> None:
    """Sending needs some text; nothing reaches the run."""
    waiting(http, platform)
    response = http.post(
        "/admin/tickets/T-1001/decision", data={"outcome": "open", "reply": "  ", "admin": "sam"}
    )
    assert response.status_code == 422
    assert platform.decisions == []


def test_a_decision_with_dagrunner_down_is_503(http: TestClient, platform: FakePlatform) -> None:
    """The admin is told dagrunner is unavailable."""
    waiting(http, platform)
    platform.down = True
    response = http.post(
        "/admin/tickets/T-1001/decision", data={"outcome": "open", "reply": "x", "admin": "sam"}
    )
    assert response.status_code == 503
    assert "connection refused" in response.text


def test_deciding_a_ticket_with_no_run_is_409(http: TestClient, platform: FakePlatform) -> None:
    """A ticket whose submit failed has nothing to decide."""
    platform.down = True
    sign_in(http)
    submit(http)
    platform.down = False
    response = http.post(
        "/admin/tickets/T-1001/decision", data={"outcome": "reject", "admin": "sam"}
    )
    assert response.status_code == 409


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
    assert "The workflow is running: classify" in page


def test_an_answered_ticket_takes_an_admin_reply_and_a_close(
    http: TestClient, store: TicketRepository
) -> None:
    """An admin reply makes an answered ticket open; closing it adds a note."""
    sign_in(http)
    submit(http, "How do I export my data?", "CSV please")
    assert deliver(http, "r:send", resolution="answered", decided_by=None)[0] == 200
    page = http.get("/admin/tickets/T-1001").text
    assert "Answered automatically. Add to the thread if needed." in page
    assert "Assistant (automatic)" in page
    response = http.post("/admin/tickets/T-1001/reply", data={"body": "Also JSON.", "admin": "jo"})
    assert response.status_code == 303
    assert store.get("T-1001").status == TicketStatus.OPEN
    assert "jo · Support team" in http.get("/admin/tickets/T-1001").text
    assert "Reply on the thread" in http.get("/admin/tickets/T-1001").text
    http.post("/admin/tickets/T-1001/close")
    ticket = store.get("T-1001")
    assert (ticket.status, ticket.messages[-1].body) == (TicketStatus.CLOSED, "Ticket closed.")


def test_closing_a_ticket_nobody_answered_is_409(http: TestClient) -> None:
    """The machine refuses the close and the app answers 409."""
    sign_in(http)
    submit(http)
    assert http.post("/admin/tickets/T-1001/close").status_code == 409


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
    """An approved reply is the admin's, under their name, and closes the ticket."""
    waiting(http, platform)
    deliver(http, "r:send", body="Refunded.")
    page = http.get("/tickets/T-1001").text
    assert "sam · Support team" in page
    assert "Closed" in page


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"ticket_id": "T-9"}, 404),
        ({"resolution": None}, 422),
        ({"kind": "acknowledgement"}, 422),
        ({"body": ""}, 422),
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
    assert http.get("/api/tickets/T-9").status_code == 404


def test_healthz(http: TestClient) -> None:
    assert http.get("/healthz").json() == {"status": "ok"}
