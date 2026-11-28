"""The root sampler: a lone query or call is not traced, every span inside a trace is."""

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ParentBased
from opentelemetry.trace import SpanKind

from modules.telemetry.services.no_lone_client_spans import NoLoneClientSpans


def test_a_client_span_is_kept_only_inside_a_trace() -> None:
    """A lone client span is dropped; a root span and the client spans under it are exported."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider(sampler=ParentBased(NoLoneClientSpans()))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("t")
    tracer.start_span("SELECT", kind=SpanKind.CLIENT).end()
    with tracer.start_as_current_span("job"):
        tracer.start_span("SELECT", kind=SpanKind.CLIENT).end()
    exported = exporter.get_finished_spans()
    assert [(span.name, span.parent is None) for span in exported] == [
        ("SELECT", False),
        ("job", True),
    ]
    assert NoLoneClientSpans().get_description() == "NoLoneClientSpans"
