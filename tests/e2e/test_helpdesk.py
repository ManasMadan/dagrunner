"""The helpdesk end to end: its own process, the platform's processes and the `helpdesk`
workflow, driven through the helpdesk's HTTP endpoints the way its pages drive them."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from helpdesk.schemas.ticket_answer import TicketAnswer
from tests.e2e.harness import Stack
from tests.support.serving import free_port, wait_until_healthy

pytestmark = pytest.mark.e2e

QUESTION = ("How do I export my data?", "I need all my projects as CSV for our audit.")
BILLING = ("Refund", "I was charged twice for November.")
SEND_FAULT = "helpdesk.send:after_send@1"
WAIT_S = 60.0


class Helpdesk:
    """The helpdesk process and a browser on it, signed in as one customer."""

    def __init__(self, url: str) -> None:
        """Point a client at the helpdesk; redirects are read, not followed."""
        self.url = url
        self.http = httpx.Client(base_url=url, timeout=10, follow_redirects=False)

    def sign_in(self, name: str) -> None:
        """Sign in as `name`, as the first page does."""
        assert self.http.post("/", data={"name": name}).status_code == 303

    def submit(self, subject: str, description: str) -> str:
        """Submit a ticket and return its ID."""
        response = self.http.post("/tickets", data={"subject": subject, "description": description})
        assert response.status_code == 303, response.text
        return response.headers["location"].removeprefix("/tickets/")

    def ticket(self, ticket_id: str) -> TicketAnswer:
        """The ticket, in step with its run."""
        response = self.http.get(f"/api/tickets/{ticket_id}")
        assert response.status_code == 200, response.text
        return TicketAnswer.model_validate_json(response.content)

    def wait(
        self, ticket_id: str, check: Callable[[TicketAnswer], bool], what: str
    ) -> TicketAnswer:
        """Poll the ticket until `check` holds."""
        deadline = time.monotonic() + WAIT_S
        while True:
            ticket = self.ticket(ticket_id)
            if check(ticket):
                return ticket
            assert time.monotonic() < deadline, f"{ticket_id} never reached {what}: {ticket}"
            time.sleep(0.2)

    def status(self, ticket_id: str, status: str) -> TicketAnswer:
        """Wait for the ticket to reach `status`."""
        return self.wait(ticket_id, lambda t: t.status == status, status)

    def decide(self, ticket_id: str, outcome: str, reply: str = "") -> None:
        """Press one of the review card's buttons."""
        response = self.http.post(
            f"/admin/tickets/{ticket_id}/decision",
            data={"outcome": outcome, "reply": reply, "admin": "sam"},
        )
        assert response.status_code == 303, response.text


@pytest.fixture(scope="module")
def helpdesk_process(
    module_stack: Stack, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[str]:
    """Run `python -m helpdesk` against the module's stack and yield its URL."""
    port = free_port()
    workdir: Path = tmp_path_factory.mktemp("helpdesk")
    env = os.environ | {
        "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
        "HELPDESK_DB_PATH": str(workdir / "helpdesk.sqlite3"),
        "HELPDESK_HOST": "127.0.0.1",
        "HELPDESK_PORT": str(port),
        "DAGRUNNER_API_URL": str(module_stack.api.base_url).rstrip("/"),
    }
    with (workdir / "helpdesk.log").open("ab") as log:
        child = subprocess.Popen(
            [sys.executable, "-m", "helpdesk"], cwd=workdir, env=env, stdout=log, stderr=log
        )
    url = f"http://127.0.0.1:{port}"
    try:
        wait_until_healthy(f"{url}/healthz")
        yield url
    finally:
        child.terminate()
        child.wait(timeout=20)


@pytest.fixture
def helpdesk(stack: Stack, helpdesk_process: str, tenant: str) -> Iterator[Helpdesk]:
    """A browser on the helpdesk, signed in as a customer of the test's own."""
    client = Helpdesk(helpdesk_process)
    client.sign_in(tenant)
    yield client
    client.http.close()


def worker(stack: Stack, helpdesk: Helpdesk, **env: str) -> None:
    """Start a 1c0.5m worker that delivers to this helpdesk."""
    stack.start_worker("1c0.5m", HELPDESK_URL=helpdesk.url, **env)


def authors(ticket: TicketAnswer) -> list[str]:
    """Who wrote each message, in order."""
    return [message.author for message in ticket.messages]


def test_a_product_question_is_answered_automatically(stack: Stack, helpdesk: Helpdesk) -> None:
    """A question ends answered, with the assistant's reply and no admin involved."""
    worker(stack, helpdesk)
    ticket_id = helpdesk.submit(*QUESTION)
    assert helpdesk.ticket(ticket_id).status in ("received", "answered")
    ticket = helpdesk.status(ticket_id, "answered")
    assert authors(ticket) == ["customer", "assistant"]
    assert ticket.run_id is not None
    run = stack.wait_for(ticket.run_id, "succeeded")
    assert [step.node for step in run.steps] == ["classify", "answer", "send"]


def test_send_and_close_delivers_the_edited_reply(stack: Stack, helpdesk: Helpdesk) -> None:
    """A billing ticket is acknowledged, waits for review, and an edited Send and close ends
    closed with the edited text from the admin."""
    worker(stack, helpdesk)
    ticket_id = helpdesk.submit(*BILLING)
    ticket = helpdesk.status(ticket_id, "awaiting_review")
    assert authors(ticket) == ["customer", "assistant"]
    assert ticket_id in ticket.messages[1].body
    helpdesk.decide(ticket_id, "closed", "Refunded, sorry about that.")
    ticket = helpdesk.status(ticket_id, "closed")
    last = ticket.messages[-1]
    assert (last.author, last.name, last.body) == ("admin", "sam", "Refunded, sorry about that.")


def test_send_keep_open_then_an_admin_reply_and_close(stack: Stack, helpdesk: Helpdesk) -> None:
    """Keep open delivers the reply and leaves the ticket open; the admin replies and closes."""
    worker(stack, helpdesk)
    ticket_id = helpdesk.submit(*BILLING)
    helpdesk.status(ticket_id, "awaiting_review")
    helpdesk.decide(ticket_id, "open", "Looking into it.")
    helpdesk.status(ticket_id, "open")
    reply = helpdesk.http.post(
        f"/admin/tickets/{ticket_id}/reply", data={"body": "Refund issued.", "admin": "sam"}
    )
    assert reply.status_code == 303
    assert helpdesk.http.post(f"/admin/tickets/{ticket_id}/close").status_code == 303
    ticket = helpdesk.ticket(ticket_id)
    assert ticket.status == "closed"
    assert [m.body for m in ticket.messages[-3:]] == [
        "Looking into it.",
        "Refund issued.",
        "Ticket closed.",
    ]


def test_reject_closes_the_ticket_with_no_reply(stack: Stack, helpdesk: Helpdesk) -> None:
    """A rejected draft never reaches the customer; the ticket closes with a note."""
    worker(stack, helpdesk)
    ticket_id = helpdesk.submit(*BILLING)
    helpdesk.status(ticket_id, "awaiting_review")
    helpdesk.decide(ticket_id, "reject")
    ticket = helpdesk.status(ticket_id, "closed")
    assert "admin" not in authors(ticket)
    assert ticket.messages[-1].body == "This ticket was closed without a reply."
    assert ticket.run_id is not None
    assert stack.run(ticket.run_id).state == "rejected"


def test_a_crash_after_the_send_leaves_one_reply(stack: Stack, helpdesk: Helpdesk) -> None:
    """The segment dies after the helpdesk took the reply; the retry sends the same key and the
    thread still has exactly one reply."""
    worker(stack, helpdesk, FAULTS=SEND_FAULT)
    ticket_id = helpdesk.submit(*QUESTION)
    ticket = helpdesk.status(ticket_id, "answered")
    assert ticket.run_id is not None
    run = stack.wait_for(ticket.run_id, "succeeded", timeout_s=WAIT_S)
    assert [step.outcome for step in run.steps if step.node == "send"] == ["failed", "succeeded"]
    assert authors(helpdesk.ticket(ticket_id)) == ["customer", "assistant"]
