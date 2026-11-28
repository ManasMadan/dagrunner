"""The platform's metric instruments."""

from dataclasses import dataclass

from opentelemetry.metrics import Counter, Histogram


@dataclass(frozen=True, slots=True)
class Metrics:
    """Every instrument the platform records on (spec section 16), built once per process.

    Durations are histograms in seconds; everything else counts.
    """

    runs_submitted: Counter
    run_events: Counter
    node_duration_s: Histogram
    segment_duration_s: Histogram
    queue_wait_s: Histogram
    retries: Counter
    llm_calls: Counter
    llm_tokens: Counter
    dead_lettered: Counter
