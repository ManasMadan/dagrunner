"""Build the platform's instruments on a meter provider."""

from opentelemetry import metrics
from opentelemetry.metrics import MeterProvider

from modules.telemetry.dto.metrics_dto import Metrics

METER = "dagrunner"


def build_metrics(provider: MeterProvider | None = None) -> Metrics:
    """Create every instrument on `provider`, or on the process's own when none is given.

    The process's provider is a proxy until `setup_telemetry` installs the real one, so the
    instruments can be built before or after it. Building them twice on one provider gives
    the same instruments back.
    """
    meter = (metrics.get_meter_provider() if provider is None else provider).get_meter(METER)
    return Metrics(
        runs_submitted=meter.create_counter("dagrunner.runs.submitted", description="Runs created"),
        run_events=meter.create_counter("dagrunner.run.events", description="Run events fired"),
        node_duration_s=meter.create_histogram(
            "dagrunner.node.duration", unit="s", description="How long a node ran"
        ),
        segment_duration_s=meter.create_histogram(
            "dagrunner.segment.duration", unit="s", description="How long a worker held a segment"
        ),
        queue_wait_s=meter.create_histogram(
            "dagrunner.queue.wait", unit="s", description="From dispatched to claimed"
        ),
        retries=meter.create_counter("dagrunner.retries", description="Retries scheduled"),
        llm_calls=meter.create_counter("dagrunner.llm.calls", description="LLM calls"),
        llm_tokens=meter.create_counter("dagrunner.llm.tokens", description="LLM tokens"),
        dead_lettered=meter.create_counter(
            "dagrunner.dead_lettered", description="Messages taken off the dead-letter queue"
        ),
    )
