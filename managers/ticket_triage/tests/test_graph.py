from dataclasses import replace
from pathlib import Path

from core.types import JsonObject, TenantId
from managers.ticket_triage.graph import build
from managers.ticket_triage.tests.support import INVOICE, OUTAGE, ExternalService
from modules.graph.services.local_runner import run_locally
from modules.graph.services.shape_of import shape_of
from modules.retry import RetrySettings
from modules.workflows import (
    NodeConcurrency,
    build_snapshot,
    get_builder,
    load_pools,
    load_workflow_file,
)
from modules.workflows.services.check_input import input_problems
from modules.workflows.tests.examples import DEFAULTS, TRIAGE_SHAPE

WORKFLOWS = Path(__file__).parents[3] / "workflows"


def test_a_low_severity_ticket_skips_approval(external: ExternalService) -> None:
    """A low ticket goes from draft straight to send, and the delivery is in the final state."""
    result = run_locally(build, INVOICE, None)
    assert result.state == "succeeded"
    assert "approved_by" not in result.values
    assert result.values["classification"] == {"category": "billing", "severity": "low"}
    delivery = result.values["delivery"]
    assert isinstance(delivery, dict)
    [stored] = external.deliveries()
    assert delivery["delivery_id"] == stored["delivery_id"]
    assert stored["body"] == {
        "ticket": INVOICE["ticket"],
        "classification": {"category": "billing", "severity": "low"},
        "reply": result.values["draft"],
    }


def test_a_medium_severity_ticket_skips_approval_too(external: ExternalService) -> None:
    """Only high severity waits for a human; a medium ticket is sent straight after the draft."""
    ticket: JsonObject = {
        "ticket": {"subject": "Export", "description": "the export shows an error"}
    }
    result = run_locally(build, ticket, None)
    assert result.state == "succeeded"
    assert "approved_by" not in result.values
    assert result.values["classification"] == {"category": "technical", "severity": "medium"}
    assert len(external.deliveries()) == 1


def test_a_high_severity_ticket_waits_then_sends_after_an_approve(
    external: ExternalService,
) -> None:
    """A high ticket pauses with the draft and classification, and sends only once approved."""
    waiting = run_locally(build, OUTAGE, None)
    assert waiting.state == "awaiting_approval"
    assert waiting.values["classification"] == {"category": "technical", "severity": "high"}
    assert isinstance(waiting.values["draft"], str)
    assert external.deliveries() == []
    done = run_locally(build, OUTAGE, "approve")
    assert (done.state, done.values["approved_by"]) == ("succeeded", "local")
    assert len(external.deliveries()) == 1


def test_a_reject_sends_nothing(external: ExternalService) -> None:
    """A rejected run ends before send."""
    assert run_locally(build, OUTAGE, "reject").state == "rejected"
    assert external.deliveries() == []


def test_the_graph_is_the_one_in_the_design() -> None:
    """classify, draft, then approval or send by severity, then send (spec section 7)."""
    shape = shape_of(build())
    assert replace(shape, input_schema=None) == replace(TRIAGE_SHAPE, input_schema=None)


def test_the_input_schema_is_the_ticket_alone() -> None:
    """The graph declares its input, so the platform can refuse a bad ticket at submit."""
    schema = shape_of(build()).input_schema
    assert schema is not None
    # Pinned in full: the schema is part of version 1's content hash, so any change to it,
    # docstrings included, needs a new version.
    assert schema == {
        "$defs": {
            "TicketDict": {
                "description": "A support ticket, as a run's input carries it.",
                "properties": {
                    "subject": {"title": "Subject", "type": "string"},
                    "description": {"title": "Description", "type": "string"},
                },
                "required": ["subject", "description"],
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
        "title": "TriageInput",
        "type": "object",
    }
    assert input_problems(schema, {"ticket": {"subject": "Refund", "description": "Twice"}}) == []
    assert input_problems(schema, {}) == ['input: "ticket" is a required property']
    assert input_problems(schema, {"ticket": {"subject": "Refund"}}) == [
        'ticket: "description" is a required property'
    ]


def test_the_graph_is_registered_as_version_1() -> None:
    """Discovery finds the builder under its name and version."""
    assert get_builder("ticket_triage", 1) is build


def test_the_yaml_registers_against_the_graph() -> None:
    """The settings file matches the graph: send retries five times and has its limits."""
    snap = build_snapshot(
        load_workflow_file(WORKFLOWS / "ticket_triage.yaml"),
        shape_of(build()),
        load_pools(WORKFLOWS / "pools.yaml"),
        DEFAULTS,
    )
    send = snap.nodes["send"]
    assert (snap.name, snap.version, snap.schedules) == ("ticket_triage", 1, ())
    assert send.retry == RetrySettings(5, 1.0, 2.0, 60.0)
    assert send.concurrency == NodeConcurrency(4, 2, {TenantId("7f3c1e0a"): 3})
    assert {node.runs_on for node in snap.nodes.values()} == {"1c0.5m"}
