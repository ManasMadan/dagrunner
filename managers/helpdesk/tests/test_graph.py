from pathlib import Path

import httpx
import pytest
from langgraph.types import Command

from core.types import JsonObject
from managers.helpdesk.errors import UnusableResponse
from managers.helpdesk.graph import build
from managers.helpdesk.tests.support import (
    BILLING,
    QUESTION,
    RUN,
    Delivery,
    binding,
    compiled,
    thread,
    ticket_input,
)
from modules.graph.dto.approval_decision_dto import ApprovalDecision
from modules.graph.services.local_runner import run_locally
from modules.graph.services.segment_bound import segment_bound
from modules.graph.services.shape_of import shape_of
from modules.retry import RetrySettings
from modules.workflows import build_snapshot, get_builder, load_pools, load_workflow_file
from modules.workflows.services.check_input import input_problems
from modules.workflows.tests.examples import DEFAULTS

WORKFLOWS = Path(__file__).parents[3] / "workflows"


def approve(response: JsonObject | None) -> ApprovalDecision:
    """An approve by `sam` with `response`."""
    return {"decision": "approve", "decided_by": "sam", "comment": None, "response": response}


def test_a_product_question_is_answered_with_no_admin(helpdesk: list[Delivery]) -> None:
    """classify -> answer -> send: one reply, resolved `answered`, approved by nobody."""
    result = run_locally(build, QUESTION, None)
    assert result.state == "succeeded"
    assert result.values["classification"] == {"category": "platform", "severity": "low"}
    [reply] = helpdesk
    assert reply.body.kind == "reply"
    assert reply.body.body.startswith("Go to Settings → Data → Export.")
    assert (reply.body.ticket_id, reply.body.resolution, reply.body.decided_by) == (
        "T-1001",
        "answered",
        None,
    )


def test_any_other_ticket_is_acknowledged_then_waits_for_review(
    helpdesk: list[Delivery],
) -> None:
    """The receipt is delivered at once, then the run pauses with the draft and classification."""
    waiting = run_locally(build, BILLING, None)
    assert waiting.state == "awaiting_approval"
    assert waiting.values["classification"] == {"category": "billing", "severity": "low"}
    assert str(waiting.values["draft"]).startswith("Thanks for writing in about billing.")
    [receipt] = helpdesk
    assert (receipt.body.kind, receipt.body.resolution, receipt.body.decided_by) == (
        "acknowledgement",
        None,
        None,
    )
    assert receipt.body.body.startswith("Hi ana, thanks for getting in touch.")


def test_an_approve_with_no_response_sends_the_draft_and_closes(helpdesk: list[Delivery]) -> None:
    """The local runner approves with no response: the draft goes out as is, closed."""
    done = run_locally(build, BILLING, "approve")
    assert done.state == "succeeded"
    receipt, reply = helpdesk
    assert receipt.body.kind == "acknowledgement"
    assert (reply.body.kind, reply.body.resolution, reply.body.decided_by) == (
        "reply",
        "closed",
        "local",
    )
    assert reply.body.body == done.values["reply"]


def test_a_reject_sends_only_the_receipt(helpdesk: list[Delivery]) -> None:
    """A rejected run ends before send."""
    assert run_locally(build, BILLING, "reject").state == "rejected"
    assert [d.body.kind for d in helpdesk] == ["acknowledgement"]


def test_the_admin_edited_reply_and_resolution_are_sent(helpdesk: list[Delivery]) -> None:
    """The response's reply and resolution replace the draft and the default `closed`."""
    graph = compiled(build)
    config = thread()
    with segment_bound(binding()):
        graph.invoke(BILLING, config)
        graph.invoke(Command(resume=approve({"reply": "Refunded.", "resolution": "open"})), config)
    receipt, reply = helpdesk
    assert (reply.body.body, reply.body.resolution, reply.body.decided_by) == (
        "Refunded.",
        "open",
        "sam",
    )
    # Each delivery carries the run's key for its own node.
    assert (receipt.key, reply.key) == (f"{RUN}:acknowledge", f"{RUN}:send")


def test_a_response_review_cannot_read_fails_the_run_for_good(helpdesk: list[Delivery]) -> None:
    """A resolution review does not know is a permanent error, and nothing more is sent."""
    graph = compiled(build)
    config = thread()
    with segment_bound(binding()):
        graph.invoke(BILLING, config)
        with pytest.raises(UnusableResponse):
            graph.invoke(Command(resume=approve({"resolution": "answered"})), config)
    assert [d.body.kind for d in helpdesk] == ["acknowledgement"]


def test_a_delivery_the_helpdesk_refuses_raises(helpdesk: list[Delivery]) -> None:
    """A ticket the helpdesk does not know is its 404, which fails the node."""
    with pytest.raises(httpx.HTTPStatusError):
        run_locally(build, ticket_input("Where do I get an API key?", "CI", "T-9"), None)
    assert helpdesk == []


def test_the_graph_has_both_paths() -> None:
    """classify branches to answer, or to acknowledge, draft and review; both end at send."""
    shape = shape_of(build())
    assert shape.nodes == ("acknowledge", "answer", "classify", "draft", "review", "send")
    assert shape.edges == (
        ("__start__", "classify", False),
        ("acknowledge", "draft", False),
        ("answer", "send", False),
        ("classify", "acknowledge", True),
        ("classify", "answer", True),
        ("draft", "review", False),
        ("review", "send", False),
        ("send", "__end__", False),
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
    """The settings file matches the graph: send retries five times, all on the small pool."""
    snap = build_snapshot(
        load_workflow_file(WORKFLOWS / "helpdesk.yaml"),
        shape_of(build()),
        load_pools(WORKFLOWS / "pools.yaml"),
        DEFAULTS,
    )
    assert (snap.name, snap.version, snap.schedules) == ("helpdesk", 1, ())
    assert snap.nodes["send"].retry == RetrySettings(5, 1.0, 2.0, 60.0)
    assert {node.runs_on for node in snap.nodes.values()} == {"1c0.5m"}
