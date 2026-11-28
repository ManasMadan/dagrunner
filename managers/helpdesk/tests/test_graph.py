from pathlib import Path

import httpx
import pytest

from core.types import JsonObject, JsonValue
from managers.helpdesk.errors import NoDecision, UnusableResponse
from managers.helpdesk.graph import build
from managers.helpdesk.nodes import act
from managers.helpdesk.schemas import HelpdeskState
from managers.helpdesk.tests.support import (
    BILLING,
    LOCKED,
    QUESTION,
    Delivery,
    ExternalService,
    ticket_input,
)
from modules.graph.services.local_runner import run_locally
from modules.graph.services.shape_of import shape_of
from modules.retry import RetrySettings
from modules.workflows import build_snapshot, get_builder, load_pools, load_workflow_file
from modules.workflows.services.check_input import input_problems
from modules.workflows.tests.examples import DEFAULTS

WORKFLOWS = Path(__file__).parents[3] / "workflows"


def decision(
    thread: list[JsonValue],
    reply: str | None,
    action: str | None = None,
    *,
    close: bool = False,
) -> JsonObject:
    """The helpdesk's decision response for one button."""
    return {"type": "decision", "thread": thread, "reply": reply, "action": action, "close": close}


def entry(author: str, body: str) -> JsonObject:
    """One thread entry."""
    return {"author": author, "body": body}


def run_of(deliveries: list[Delivery]) -> str:
    """The run ID, read from the acknowledgement's key."""
    return deliveries[0].key.removesuffix(":acknowledge")


def test_a_product_question_is_answered_then_waits_on_the_customer(
    helpdesk: list[Delivery],
) -> None:
    """classify -> answer -> act -> propose -> review: the answer goes out as the assistant's,
    resolved `answered`, then the run pauses with an empty proposal and no LLM call."""
    waiting = run_locally(build, QUESTION, None)
    assert waiting.state == "awaiting_approval"
    assert waiting.values == {
        "turn": 0,
        "waiting_on": "customer",
        "customer_messages": 1,
        "classification": {"category": "platform", "severity": "low"},
        "draft": None,
        "action": None,
        "suggest_close": False,
        "close_reason": None,
    }
    [reply] = helpdesk
    assert reply.key.endswith(":act:0")
    assert reply.body.body is not None
    assert reply.body.body.startswith("Go to Settings → Data → Export.")
    assert (reply.body.kind, reply.body.resolution, reply.body.decided_by, reply.body.action) == (
        "reply",
        "answered",
        None,
        None,
    )


def test_a_local_approve_with_no_response_closes_with_no_reply(helpdesk: list[Delivery]) -> None:
    """The local runner's approve carries no response, which closes the ticket on the first
    pause, so a local run always ends."""
    done = run_locally(build, QUESTION, "approve")
    assert done.state == "succeeded"
    assert done.values["closed"] is True
    answered, closing = helpdesk
    assert answered.body.resolution == "answered"
    assert (closing.key, closing.body.body, closing.body.resolution) == (
        f"{answered.key.removesuffix(':act:0')}:act:1",
        None,
        "closed",
    )
    assert closing.body.decided_by == "local"
    assert done.values["thread"] == [
        entry("customer", "I need all my projects as CSV for our audit."),
        entry("assistant", str(answered.body.body)),
    ]


def test_a_refund_is_approved_then_the_customer_thanks_and_it_closes(
    helpdesk: list[Delivery], external: ExternalService
) -> None:
    """Approve the refund and keep open; the customer's thanks re-plans to a close; send and
    close. One refund at the external service, three deliveries, no key used twice."""
    first = entry("customer", "I was charged twice for November, $49.")
    edited = entry("admin", "Refunded your $49.")
    thanks = entry("customer", "Thanks, that fixed it")
    done = run_locally(
        build,
        BILLING,
        "approve",
        responses=[
            decision([first], "Refunded your $49.", "approve"),
            {"type": "customer_replied", "thread": [first, edited, thanks]},
            decision([first, edited, thanks], "Bye now.", close=True),
        ],
    )
    assert done.state == "succeeded"
    run = run_of(helpdesk)
    receipt, refunded, closing = helpdesk
    assert [d.key for d in helpdesk] == [f"{run}:acknowledge", f"{run}:act:1", f"{run}:act:3"]
    assert receipt.body.kind == "acknowledgement"
    assert refunded.body.action is not None
    assert (refunded.body.body, refunded.body.resolution, refunded.body.decided_by) == (
        "Refunded your $49.",
        "open",
        "local",
    )
    [action] = external.deliveries()
    assert action["key"] == f"{run}:act:1:issue_refund"
    assert action["body"] == {
        "tool": "issue_refund",
        "ticket_id": "T-1001",
        "args": {"reason": "I was charged twice for November, $49.", "amount_usd": 49.0},
    }
    assert (refunded.body.action.tool, refunded.body.action.label) == ("issue_refund", "refund")
    assert refunded.body.action.reference == action["delivery_id"]
    assert (closing.body.body, closing.body.resolution, closing.body.action) == (
        "Bye now.",
        "closed",
        None,
    )
    # The last proposal answered the thanks: a sign-off, suggesting the close.
    proposal = done.values["proposal"]
    assert isinstance(proposal, dict)
    assert (proposal["turn"], proposal["suggest_close"], proposal["action"]) == (2, True, None)
    assert proposal["close_reason"] == "The customer says it is solved."
    assert done.values["actions_done"] == [
        {
            "tool": "issue_refund",
            "label": "refund",
            "reference": action["delivery_id"],
            "args": {"reason": "I was charged twice for November, $49.", "amount_usd": 49.0},
        }
    ]


def test_a_rejected_action_never_runs_and_is_not_proposed_again(
    helpdesk: list[Delivery], external: ExternalService
) -> None:
    """Reject with a cleared reply, keep open: nothing goes to the external service, the
    delivery has no body, and the redraft suggests no action."""
    first = entry("customer", "I can't log in, password not working.")
    done = run_locally(build, LOCKED, "approve", responses=[decision([first], None, "reject")])
    assert done.state == "succeeded"
    assert external.deliveries() == []
    _, rejected, closing = helpdesk
    assert (rejected.body.body, rejected.body.resolution, rejected.body.action) == (
        None,
        "open",
        None,
    )
    assert closing.body.resolution == "closed"
    assert done.values["actions_declined"] == ["reset_password"]
    proposal = done.values["proposal"]
    assert isinstance(proposal, dict)
    assert (proposal["turn"], proposal["waiting_on"], proposal["action"]) == (1, "admin", None)


@pytest.mark.parametrize(
    "response",
    [
        {"reply": "Refunded.", "resolution": "open"},
        {"type": "decision", "thread": [], "reply": None, "action": None},
        {"type": "customer_replied", "thread": [{"author": "bot", "body": "hi"}]},
    ],
)
def test_a_response_review_cannot_read_fails_the_run_for_good(
    helpdesk: list[Delivery], response: JsonObject
) -> None:
    """Anything but a whole decision or customer reply is a permanent error."""
    with pytest.raises(UnusableResponse):
        run_locally(build, BILLING, "approve", responses=[response])
    assert [d.body.kind for d in helpdesk] == ["acknowledgement"]


def test_a_decision_on_an_action_nobody_suggested_is_refused(helpdesk: list[Delivery]) -> None:
    """Approving when the proposal has no action is a permanent error, and nothing is sent."""
    with pytest.raises(UnusableResponse, match="suggested none"):
        run_locally(build, QUESTION, "approve", responses=[decision([], None, "approve")])
    assert len(helpdesk) == 1


def test_act_with_no_decision_raises() -> None:
    """The edges never send act a run with no decision; if one came, it fails for good."""
    state: HelpdeskState = {
        "ticket": {"id": "T-1", "customer": "ana", "subject": "s", "description": "d"},
        "classification": {"category": "other", "severity": "low"},
        "turn": 1,
        "thread": [],
        "actions_done": [],
        "actions_declined": [],
        "closed": False,
        "proposal": {
            "turn": 1,
            "waiting_on": "customer",
            "customer_messages": 0,
            "classification": {"category": "other", "severity": "low"},
            "draft": None,
            "action": None,
            "suggest_close": False,
            "close_reason": None,
        },
        "decision": None,
    }
    with pytest.raises(NoDecision):
        act(state)


def test_a_delivery_the_helpdesk_refuses_raises(helpdesk: list[Delivery]) -> None:
    """A ticket the helpdesk does not know is its 404, which fails the node."""
    with pytest.raises(httpx.HTTPStatusError):
        run_locally(build, ticket_input("Where do I get an API key?", "CI", "T-9"), None)
    assert helpdesk == []


def test_the_graph_loops_until_the_admin_closes() -> None:
    """classify branches to answer or acknowledge; both join the propose, review, act loop."""
    shape = shape_of(build())
    assert shape.nodes == ("acknowledge", "act", "answer", "classify", "propose", "review")
    assert shape.edges == (
        ("__start__", "classify", False),
        ("acknowledge", "propose", False),
        ("act", "__end__", True),
        ("act", "propose", True),
        ("answer", "act", False),
        ("classify", "acknowledge", True),
        ("classify", "answer", True),
        ("propose", "review", False),
        ("review", "act", True),
        ("review", "propose", True),
    )
    assert shape.entry_nodes == ("classify",)


def test_the_input_schema_is_the_ticket_alone() -> None:
    """The graph declares its input, so the platform refuses a bad ticket at submit."""
    schema = shape_of(build()).input_schema
    assert schema is not None
    # Pinned in full: the schema is part of version 1's content hash, so any change to it,
    # docstrings included, needs a new version.
    assert schema == {
        "$defs": {
            "TicketDict": {
                "description": "A support ticket as the helpdesk submits it.",
                "properties": {
                    "id": {"title": "Id", "type": "string"},
                    "customer": {"title": "Customer", "type": "string"},
                    "subject": {"title": "Subject", "type": "string"},
                    "description": {"title": "Description", "type": "string"},
                },
                "required": ["id", "customer", "subject", "description"],
                "title": "TicketDict",
                "type": "object",
            }
        },
        "description": (
            "What a run starts with: the ticket. It is the graph's `input_schema`, so the "
            "platform\nrefuses any other shape at submit."
        ),
        "properties": {"ticket": {"$ref": "#/$defs/TicketDict"}},
        "required": ["ticket"],
        "title": "HelpdeskInput",
        "type": "object",
    }
    assert input_problems(schema, BILLING) == []
    assert input_problems(
        schema, {"ticket": {"id": "T-1", "subject": "a", "description": "b"}}
    ) == ['ticket: "customer" is a required property']


def test_the_graph_is_registered_as_version_1() -> None:
    """Discovery finds the builder under its name and version."""
    assert get_builder("helpdesk", 1) is build


def test_the_yaml_registers_against_the_graph() -> None:
    """The settings file matches the graph: act retries five times, all on the small pool."""
    snap = build_snapshot(
        load_workflow_file(WORKFLOWS / "helpdesk.yaml"),
        shape_of(build()),
        load_pools(WORKFLOWS / "pools.yaml"),
        DEFAULTS,
    )
    assert (snap.name, snap.version, snap.schedules) == ("helpdesk", 1, ())
    assert snap.nodes["act"].retry == RetrySettings(5, 1.0, 2.0, 60.0)
    assert {node.runs_on for node in snap.nodes.values()} == {"1c0.5m"}
