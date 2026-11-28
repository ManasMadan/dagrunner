"""The helpdesk end to end: its own process, the platform's processes and the `helpdesk`
workflow, driven through the helpdesk's HTTP endpoints the way its pages drive them. Every
ticket is one run that loops, a turn per admin click, until the admin closes it."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from pydantic import TypeAdapter

from external.schemas.delivery_record import DeliveryRecord
from helpdesk.schemas.proposal_answer import ProposalAnswer
from helpdesk.schemas.ticket_answer import TicketAnswer
from tests.e2e.harness import Stack
from tests.support.serving import free_port, wait_until_healthy

pytestmark = pytest.mark.e2e

QUESTION = ("How do I export my data?", "I need all my projects as CSV for our audit.")
REFUND = ("Refund", "I was charged twice for November, $49.")
LOCKED = ("Locked out", "I can't log in, password not working.")
ACTION_FAULT = "helpdesk.act:after_action@1"
DELIVERIES = TypeAdapter(list[DeliveryRecord])
WAIT_S = 60.0


def plan(ticket: TicketAnswer) -> ProposalAnswer:
    """The proposal the ticket's run waits with; there must be one."""
    assert ticket.proposal is not None, ticket
    return ProposalAnswer.model_validate(ticket.proposal)


def tool(ticket: TicketAnswer) -> str | None:
    """The tool the waiting proposal suggests, or None."""
    action = plan(ticket).action
    return None if action is None else action.tool


def has_turn(ticket: TicketAnswer, turn: int) -> bool:
    """Whether the run waits with the proposal for `turn`."""
    return ticket.proposal is not None and plan(ticket).turn == turn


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

    def turn(self, ticket_id: str, turn: int, status: str) -> TicketAnswer:
        """Wait for the run to pause with the proposal for `turn` and the ticket in `status`;
        a click is only made on a proposal that is there."""
        return self.wait(
            ticket_id,
            lambda t: t.status == status and has_turn(t, turn),
            f"turn {turn} in {status}",
        )

    def status(self, ticket_id: str, status: str) -> TicketAnswer:
        """Wait for the ticket to reach `status`."""
        return self.wait(ticket_id, lambda t: t.status == status, status)

    def decide(self, ticket_id: str, do: str, turn: int, reply: str = "") -> None:
        """Press one of the decision form's buttons."""
        response = self.http.post(
            f"/admin/tickets/{ticket_id}/decision",
            data={"do": do, "turn": str(turn), "reply": reply, "admin": "sam"},
        )
        assert response.status_code == 303, response.text

    def reply(self, ticket_id: str, body: str) -> None:
        """Send a reply from the customer's reply box."""
        response = self.http.post(f"/tickets/{ticket_id}/reply", data={"body": body})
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


def external_keys(stack: Stack, run_id: str | None) -> list[str]:
    """The keys the external service holds for the run's actions."""
    assert run_id is not None
    response = stack.external.get("/deliveries")
    assert response.status_code == 200, response.text
    records = DELIVERIES.validate_json(response.content)
    return [r.key for r in records if r.key.startswith(run_id)]


def test_a_product_question_is_answered_then_closed_by_the_admin(
    stack: Stack, helpdesk: Helpdesk
) -> None:
    """The assistant answers with no admin; the run then waits until the admin closes it."""
    worker(stack, helpdesk)
    ticket_id = helpdesk.submit(*QUESTION)
    ticket = helpdesk.turn(ticket_id, 0, "answered")
    assert [m.author for m in ticket.messages] == ["customer", "assistant"]
    assert plan(ticket).waiting_on == "customer"
    helpdesk.decide(ticket_id, "close", 0)
    ticket = helpdesk.status(ticket_id, "closed")
    assert ticket.run_id is not None
    run = stack.wait_for(ticket.run_id, "succeeded")
    # A pause records the review once as paused and once as succeeded, so only the steps that
    # finished show the path.
    nodes = [step.node for step in run.steps if step.outcome == "succeeded"]
    assert nodes == ["classify", "answer", "act", "propose", "review", "act"]


def test_a_refund_runs_once_and_closes_after_the_customer_says_thanks(
    stack: Stack, helpdesk: Helpdesk
) -> None:
    """An approved refund runs once against the external service with its turn's key; the
    customer's thanks re-plans the run, which suggests closing; Send and close ends it."""
    worker(stack, helpdesk)
    ticket_id = helpdesk.submit(*REFUND)
    ticket = helpdesk.turn(ticket_id, 0, "awaiting_review")
    assert tool(ticket) == "issue_refund"
    helpdesk.decide(ticket_id, "approve", 0, "Refunded, sorry about that.")
    ticket = helpdesk.turn(ticket_id, 1, "open")
    bodies = [m.body for m in ticket.messages]
    assert bodies[-1] == "Refunded, sorry about that."
    assert bodies[-2].startswith("Action taken: refund (reference ")
    assert external_keys(stack, ticket.run_id) == [f"{ticket.run_id}:act:1:issue_refund"]
    helpdesk.reply(ticket_id, "Thanks, that fixed it")
    ticket = helpdesk.turn(ticket_id, 2, "awaiting_review")
    assert plan(ticket).suggest_close
    helpdesk.decide(ticket_id, "send_close", 2, "Glad to hear it.")
    ticket = helpdesk.status(ticket_id, "closed")
    assert [m.body for m in ticket.messages[-2:]] == ["Glad to hear it.", "Ticket closed."]
    assert external_keys(stack, ticket.run_id) == [f"{ticket.run_id}:act:1:issue_refund"]


def test_a_rejected_reset_is_not_proposed_again_and_never_runs(
    stack: Stack, helpdesk: Helpdesk
) -> None:
    """A rejected password reset with a cleared reply sends nothing; the customer's message is
    still the last word, so the run drafts again, with no action this time; the ticket closes
    with no reply and nothing sent outside."""
    worker(stack, helpdesk)
    ticket_id = helpdesk.submit(*LOCKED)
    ticket = helpdesk.turn(ticket_id, 0, "awaiting_review")
    assert tool(ticket) == "reset_password"
    helpdesk.decide(ticket_id, "reject", 0)
    ticket = helpdesk.turn(ticket_id, 1, "awaiting_review")
    assert plan(ticket).waiting_on == "admin"
    assert tool(ticket) is None
    helpdesk.decide(ticket_id, "close", 1)
    ticket = helpdesk.status(ticket_id, "closed")
    assert "admin" not in [m.author for m in ticket.messages]
    assert external_keys(stack, ticket.run_id) == []


def test_a_customer_reply_while_the_run_is_busy_is_still_seen(
    stack: Stack, helpdesk: Helpdesk
) -> None:
    """A reply sent while the run is still classifying lands before its first pause; that
    proposal is behind the thread, so the helpdesk resumes the run, which plans again."""
    worker(stack, helpdesk, MOCK_LLM_DELAY_S="1")
    ticket_id = helpdesk.submit(*REFUND)
    helpdesk.reply(ticket_id, "Any update?")
    ticket = helpdesk.wait(
        ticket_id,
        lambda t: t.proposal is not None and plan(t).customer_messages == 2,
        "a proposal that saw the reply",
    )
    assert ticket.run_id is not None
    approvals = stack.run(ticket.run_id).approvals
    assert [(a.decided_by, a.comment) for a in approvals] == [("helpdesk", "customer replied")]


def test_a_crash_after_the_action_leaves_one_refund(stack: Stack, helpdesk: Helpdesk) -> None:
    """The segment dies after the external service took the refund; the retried `act` sends
    the same key, so there is one refund and one note of it."""
    worker(stack, helpdesk, FAULTS=ACTION_FAULT)
    ticket_id = helpdesk.submit(*REFUND)
    helpdesk.turn(ticket_id, 0, "awaiting_review")
    helpdesk.decide(ticket_id, "approve", 0, "Refunded.")
    ticket = helpdesk.turn(ticket_id, 1, "open")
    assert external_keys(stack, ticket.run_id) == [f"{ticket.run_id}:act:1:issue_refund"]
    notes = [m.body for m in ticket.messages if m.body.startswith("Action taken:")]
    assert len(notes) == 1
    assert ticket.run_id is not None
    run = stack.run(ticket.run_id)
    assert [s.outcome for s in run.steps if s.node == "act"] == ["failed", "succeeded"]
