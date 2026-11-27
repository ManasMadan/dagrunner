"""A span and a duration per node the segment runs."""

from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from modules.telemetry import Metrics
from modules.telemetry.services.node_tracer import NodeTracer
from modules.telemetry.services.trace_context import continue_trace
from tests.support.builders import run
from tests.support.fakes import FakeClock
from tests.support.telemetry import attrs, finished, parent_of, span_id_of, sums

RUN = run(workflow_name="linear")
TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"


def test_a_node_gets_a_span_under_the_segment_and_its_duration(
    spans: InMemorySpanExporter, metrics: Metrics, reader: InMemoryMetricReader, clock: FakeClock
) -> None:
    """`node a` sits under the context it started in, and its duration comes from the clock."""
    nodes = NodeTracer(metrics, clock)
    with continue_trace(TRACEPARENT):
        nodes.node_started(RUN, "a")
    clock.advance(2.5)
    nodes.node_finished(RUN, "a", failed=False)
    span = finished(spans)["node a"]
    assert parent_of(span) == span_id_of(TRACEPARENT)
    assert span.status.status_code is StatusCode.UNSET
    assert (span.attributes or {})["dagrunner.run_id"] == str(RUN.id)
    assert sums(reader)["dagrunner.node.duration"] == {attrs(workflow="linear", node="a"): 2.5}


def test_a_failed_node_ends_its_span_as_an_error(
    spans: InMemorySpanExporter, metrics: Metrics, clock: FakeClock
) -> None:
    """A node whose finish carries an error is marked so."""
    nodes = NodeTracer(metrics, clock)
    nodes.node_started(RUN, "b")
    nodes.node_finished(RUN, "b", failed=True)
    assert finished(spans)["node b"].status.status_code is StatusCode.ERROR


def test_closing_ends_the_spans_still_open(
    spans: InMemorySpanExporter, metrics: Metrics, reader: InMemoryMetricReader, clock: FakeClock
) -> None:
    """A segment that stops early (a lost run, a broken stream) leaves no span unended."""
    nodes = NodeTracer(metrics, clock)
    nodes.node_started(RUN, "c")
    nodes.close()
    nodes.close()
    assert finished(spans)["node c"].status.status_code is StatusCode.ERROR
    assert "dagrunner.node.duration" not in sums(reader)


def test_a_finish_with_no_start_is_ignored(
    spans: InMemorySpanExporter, metrics: Metrics, reader: InMemoryMetricReader, clock: FakeClock
) -> None:
    """Telemetry never breaks a segment: a finish it did not see start records nothing."""
    NodeTracer(metrics, clock).node_finished(RUN, "d", failed=False)
    assert spans.get_finished_spans() == ()
    assert sums(reader) == {}
