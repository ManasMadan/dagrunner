"""The platform's instruments and the names they export under."""

from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from modules.telemetry import Metrics
from modules.telemetry.services.build_metrics import build_metrics
from tests.support.telemetry import sums


def test_the_metric_names(metrics: Metrics, reader: InMemoryMetricReader) -> None:
    """Each instrument exports under its `dagrunner.` name once it has a value."""
    for counter in (
        metrics.runs_submitted,
        metrics.run_events,
        metrics.retries,
        metrics.llm_calls,
        metrics.llm_tokens,
        metrics.dead_lettered,
    ):
        counter.add(1)
    metrics.node_duration_s.record(1.0)
    metrics.queue_wait_s.record(1.0)
    metrics.segment_duration_s.record(1.0)
    assert set(sums(reader)) == {
        "dagrunner.runs.submitted",
        "dagrunner.run.events",
        "dagrunner.node.duration",
        "dagrunner.queue.wait",
        "dagrunner.retries",
        "dagrunner.llm.calls",
        "dagrunner.llm.tokens",
        "dagrunner.segment.duration",
        "dagrunner.dead_lettered",
    }


def test_with_no_provider_the_global_one_is_used() -> None:
    """A process builds its instruments on whatever provider `setup_telemetry` installed."""
    assert isinstance(build_metrics(), Metrics)
