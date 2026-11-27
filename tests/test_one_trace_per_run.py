"""One trace per run, across the request, every segment and every node (spec section 16).

The worker and its child are separate processes, which an in-memory exporter cannot see into,
so each segment runs here in-process exactly as they wire it: the worker opens its `segment`
span in the run's trace, and the child continues the context it is handed and runs the graph
with a `NodeTracer`.
"""

import sys

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from apps.api.app import create_app
from apps.platform import Platform
from core.types import RunId
from modules.graph.services.checkpointer import open_checkpointer
from modules.retry import DefaultErrorClassifier
from modules.runs import Run, RunFilter, RunState, Trigger
from modules.runs.schemas.run_accepted import RunAccepted
from modules.telemetry.services.build_metrics import build_metrics
from modules.telemetry.services.node_tracer import NodeTracer
from modules.telemetry.services.trace_context import (
    continue_trace,
    current_traceparent,
    span_in_trace,
)
from modules.workers.services.segment_runner import SegmentRunner
from modules.workflows import discover_workflows
from tests.support.platform import SAMPLE_MANAGERS, fake_clock
from tests.support.telemetry import (
    finished,
    own_id,
    parent_of,
    span_id_of,
    trace_id_of,
    trace_of,
)

pytestmark = pytest.mark.integration

POOL = "1c0.5m"
tracer = trace.get_tracer(__name__)


def submit(platform: Platform, workflow: str, traceparent: str | None) -> Run:
    """Submit a run through the API; the request carries `traceparent` when it is given."""
    headers = {} if traceparent is None else {"traceparent": traceparent}
    with TestClient(create_app(platform)) as api:
        response = api.post(
            "/runs", json={"workflow": workflow, "input": {"ran": []}}, headers=headers
        )
    assert response.status_code == 202
    accepted = RunAccepted.model_validate_json(response.content)
    with platform.uow_factory() as uow:
        run = uow.runs.get(RunId(accepted.run_id))
    assert run is not None
    return run


def run_segment(platform: Platform, run: Run) -> Run:
    """Claim the run and run its next segment as a worker and its child would; record it."""
    discover_workflows(SAMPLE_MANAGERS)
    claimed = platform.claim.execute(run.id, "w1", POOL)
    assert claimed is not None
    with (
        span_in_trace("segment", claimed.traceparent) as handed_to_child,
        continue_trace(handed_to_child),
        open_checkpointer(platform.settings.psycopg_url) as saver,
    ):
        runner = SegmentRunner(
            platform.uow_factory,
            saver,
            DefaultErrorClassifier(),
            platform.clock,
            frozenset(),
            sys.exit,
            NodeTracer(build_metrics(), platform.clock),
        )
        report = runner.run(run.id, claimed.segment, POOL)
        assert report is not None
        done = platform.complete.execute(run.id, claimed.segment, report)
    assert done is not None
    return done


def test_the_request_the_segment_and_its_nodes_share_one_trace(
    platform: Platform, spans: InMemorySpanExporter
) -> None:
    """The run carries the caller's trace through the API; the segment and nodes join it."""
    with tracer.start_as_current_span("request"):
        run = submit(platform, "linear", current_traceparent())
    done = run_segment(platform, run)
    assert done.state is RunState.SUCCEEDED
    found = finished(spans)
    request, server, segment = found["request"], found["POST /runs"], found["segment"]
    assert {trace_of(span) for span in spans.get_finished_spans()} == {trace_of(request)}
    assert parent_of(server) == own_id(request)
    assert parent_of(segment) == span_id_of(run.traceparent)
    assert [name for name, span in found.items() if parent_of(span) == own_id(segment)] == [
        "node a",
        "node b",
        "node c",
    ]


def test_a_segment_after_an_approval_joins_the_same_trace(
    platform: Platform, spans: InMemorySpanExporter
) -> None:
    """The segment that resumes after the decision is in the request's trace too."""
    with tracer.start_as_current_span("request"):
        run = submit(platform, "gated", current_traceparent())
    paused = run_segment(platform, run)
    assert paused.state is RunState.AWAITING_APPROVAL
    platform.decide.execute(run.id, "approve", "ana", None)
    assert run_segment(platform, run).state is RunState.SUCCEEDED
    traces = {trace_of(span) for span in spans.get_finished_spans()}
    assert traces == {trace_of(finished(spans)["request"])}
    names = [span.name for span in spans.get_finished_spans()]
    assert names.count("segment") == 2
    assert names.count("node gate") == 2


def test_a_request_without_a_trace_starts_one_the_run_keeps(
    platform: Platform, spans: InMemorySpanExporter
) -> None:
    """A caller that sends no traceparent gets the API's server span as the root of the run's
    trace, and the segment joins it."""
    run = submit(platform, "linear", None)
    run_segment(platform, run)
    found = finished(spans)
    server = found["POST /runs"]
    assert parent_of(server) is None
    assert trace_of(found["segment"]) == trace_of(server) == trace_id_of(run.traceparent)
    assert "run" not in found


def test_a_cron_run_gets_a_trace_of_its_own(
    platform: Platform, spans: InMemorySpanExporter
) -> None:
    """The scheduler's runs come from the platform's creator, so each starts its own trace.

    The samples register at 09:00, so `versioned`'s hourly entry is due at 10:00.
    """
    fake_clock(platform).advance(3600)
    with tracer.start_as_current_span("tick"):
        assert platform.fire_schedules.execute() == 1
    with platform.uow_factory() as uow:
        (run,) = [
            run for run in uow.runs.list(RunFilter(), 10, None) if run.trigger is Trigger.CRON
        ]
    found = finished(spans)
    assert trace_of(found["run"]) == trace_id_of(run.traceparent)
    assert trace_id_of(run.traceparent) != trace_of(found["tick"])
    assert parent_of(found["run"]) is None
