"""Read what the in-memory span exporter and metric reader caught."""

from opentelemetry.sdk.metrics.export import (
    HistogramDataPoint,
    InMemoryMetricReader,
    NumberDataPoint,
)
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

type Attributes = frozenset[tuple[str, object]]


def finished(spans: InMemorySpanExporter) -> dict[str, ReadableSpan]:
    """The spans ended so far, by name; each test names its spans apart."""
    return {span.name: span for span in spans.get_finished_spans()}


def trace_id_of(traceparent: str | None) -> int:
    """The trace ID a W3C traceparent names."""
    assert traceparent is not None
    return int(traceparent.split("-")[1], 16)


def span_id_of(traceparent: str | None) -> int:
    """The span ID a W3C traceparent names."""
    assert traceparent is not None
    return int(traceparent.split("-")[2], 16)


def trace_of(span: ReadableSpan) -> int:
    """The trace ID of a finished span."""
    assert span.context is not None
    return span.context.trace_id


def parent_of(span: ReadableSpan) -> int | None:
    """The span ID of a finished span's parent, or None for a root."""
    return None if span.parent is None else span.parent.span_id


def own_id(span: ReadableSpan) -> int:
    """The span ID of a finished span."""
    assert span.context is not None
    return span.context.span_id


def sums(reader: InMemoryMetricReader) -> dict[str, dict[Attributes, float]]:
    """Each metric's value per attribute set: a counter's total, a histogram's sum."""
    data = reader.get_metrics_data()
    found: dict[str, dict[Attributes, float]] = {}
    if data is None:
        return found
    for resource in data.resource_metrics:
        for scope in resource.scope_metrics:
            for metric in scope.metrics:
                points = found.setdefault(metric.name, {})
                for point in metric.data.data_points:
                    key = frozenset((point.attributes or {}).items())
                    points[key] = _value(point)
    return found


def _value(point: object) -> float:
    """A counter point's value or a histogram point's sum."""
    if isinstance(point, HistogramDataPoint):
        return point.sum
    assert isinstance(point, NumberDataPoint)
    return point.value


def attrs(**values: object) -> Attributes:
    """An attribute set, written as keyword arguments."""
    return frozenset(values.items())
