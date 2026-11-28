"""The segment span that records its own length."""

import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from modules.telemetry import Metrics
from modules.telemetry.services.timed_span import timed_span
from tests.support.telemetry import attrs, finished, sums


def test_the_span_is_exported_and_its_length_recorded_even_when_the_block_fails(
    spans: InMemorySpanExporter, metrics: Metrics, reader: InMemoryMetricReader
) -> None:
    """A block that raises still ends its span and records one duration."""
    handed: list[str | None] = []

    def segment() -> None:
        with timed_span(metrics.segment_duration_s, {"pool": "2c2m"}, "segment", None) as child:
            handed.append(child)
            raise RuntimeError("child died")

    with pytest.raises(RuntimeError):
        segment()
    assert handed != [None]
    assert "segment" in finished(spans)
    [(key, total)] = sums(reader)["dagrunner.segment.duration"].items()
    assert key == attrs(pool="2c2m")
    assert total >= 0
