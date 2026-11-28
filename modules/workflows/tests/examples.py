"""The settings example of spec section 7 and the shape of its graph, shared by the tests."""

from pathlib import Path

from core.types import JsonObject
from modules.retry import RetrySettings
from modules.workflows import GraphShape, NodeDefaults, Pool, WorkflowFile, load_workflow_file

EXAMPLE_YAML = """\
name: ticket_triage
version: 1
description: Classify a ticket, draft a reply, approve if high severity, send.
schedules:
  - name: hourly-tenant-a
    cron: "0 * * * *"
    tenant_id: 7f3c1e0a
    input: {ticket: {subject: "...", description: "..."}}
concurrency:
  max_runs: 20
  per_tenant:
    max_runs: 5
    overrides:
      7f3c1e0a: 15
defaults:
  runs_on: 1c0.5m
  resources: {cpu: 250m, memory: 256Mi}
  timeout: 120s
  retry: {max_attempts: 3, initial_delay: 1s, backoff_factor: 2, max_delay: 60s}
nodes:
  send:
    retry: {max_attempts: 5}
    concurrency:
      max: 4
      per_tenant:
        max: 2
        overrides: {7f3c1e0a: 3}
"""

# A ticket input schema in plain JSON Schema, smaller than the one LangGraph writes.
TICKET_INPUT: JsonObject = {
    "type": "object",
    "properties": {
        "ticket": {
            "type": "object",
            "properties": {"subject": {"type": "string"}, "description": {"type": "string"}},
            "required": ["subject", "description"],
        }
    },
    "required": ["ticket"],
}

TRIAGE_SHAPE = GraphShape(
    nodes=("approval", "classify", "draft", "send"),
    edges=(
        ("__start__", "classify", False),
        ("approval", "send", False),
        ("classify", "draft", False),
        ("draft", "approval", True),
        ("draft", "send", True),
        ("send", "__end__", False),
    ),
    entry_nodes=("classify",),
    input_schema=TICKET_INPUT,
)

POOLS = {
    "1c0.5m": Pool("1c0.5m", 1000, 512 * 1024**2),
    "2c2m": Pool("2c2m", 2000, 2 * 1024**3),
}

DEFAULTS = NodeDefaults(timeout_s=300.0, retry=RetrySettings(3, 1.0, 2.0, 60.0))


def write(folder: Path, text: str, name: str = "workflow.yaml") -> Path:
    """Write a settings file into `folder` and return its path."""
    path = folder / name
    path.write_text(text)
    return path


def example(folder: Path) -> WorkflowFile:
    """Load the section 7 example through the real loader."""
    return load_workflow_file(write(folder, EXAMPLE_YAML))
