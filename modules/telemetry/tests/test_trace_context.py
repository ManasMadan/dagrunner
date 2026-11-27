"""Trace context in and out of W3C traceparent strings, on the SDK's in-memory exporter."""

from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from modules.telemetry.services.trace_context import (
    continue_trace,
    current_traceparent,
    new_root_traceparent,
    span_in_trace,
)
from tests.support.telemetry import (
    finished,
    own_id,
    parent_of,
    span_id_of,
    trace_id_of,
    trace_of,
)

tracer = trace.get_tracer(__name__)


def test_a_trace_continues_across_a_traceparent(spans: InMemorySpanExporter) -> None:
    """A span opened inside `continue_trace(current_traceparent())` joins the first trace."""
    with tracer.start_as_current_span("request"):
        traceparent = current_traceparent()
    with continue_trace(traceparent), tracer.start_as_current_span("segment"):
        pass
    found = finished(spans)
    request, segment = found["request"], found["segment"]
    assert trace_of(segment) == trace_of(request) == trace_id_of(traceparent)
    assert parent_of(segment) == own_id(request)


def test_there_is_no_traceparent_outside_a_span(spans: InMemorySpanExporter) -> None:
    """With no span open there is no trace to pass on."""
    assert current_traceparent() is None


def test_a_new_root_is_a_trace_of_its_own_even_inside_another(spans: InMemorySpanExporter) -> None:
    """A run made inside some other span still starts its own trace, under a `run` span."""
    with tracer.start_as_current_span("other"):
        root = new_root_traceparent()
    found = finished(spans)
    assert trace_id_of(root) != trace_of(found["other"])
    assert trace_of(found["run"]) == trace_id_of(root)
    assert parent_of(found["run"]) is None
    assert own_id(found["run"]) == span_id_of(root)


def test_continuing_no_trace_starts_a_fresh_one(spans: InMemorySpanExporter) -> None:
    """A run with no traceparent is not folded into whatever span happens to be open."""
    with (
        tracer.start_as_current_span("outer"),
        continue_trace(None),
        tracer.start_as_current_span("inner"),
    ):
        pass
    found = finished(spans)
    assert parent_of(found["inner"]) is None
    assert trace_of(found["inner"]) != trace_of(found["outer"])


def test_a_span_in_a_trace_gives_its_own_traceparent(spans: InMemorySpanExporter) -> None:
    """The segment span joins the run's trace and hands the child a context under itself."""
    with tracer.start_as_current_span("request"):
        traceparent = current_traceparent()
    with span_in_trace("segment", traceparent) as inner:
        pass
    found = finished(spans)
    assert parent_of(found["segment"]) == span_id_of(traceparent)
    assert (trace_id_of(inner), span_id_of(inner)) == (
        trace_id_of(traceparent),
        own_id(found["segment"]),
    )
