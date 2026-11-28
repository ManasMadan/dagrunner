"""A span in a run's trace that also records how long it was open."""

import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager

from opentelemetry.metrics import Histogram

from modules.telemetry.services.trace_context import span_in_trace


@contextmanager
def timed_span(
    duration_s: Histogram, attributes: Mapping[str, str], name: str, traceparent: str | None
) -> Generator[str | None]:
    """Open span `name` as `span_in_trace` does, and record its length on `duration_s`.

    The worker wraps each segment in it, so segment durations come from the long-lived worker
    rather than from the segment child, which exits after one point. The length is read from a
    monotonic clock and recorded however the block ends.
    """
    started_s = time.monotonic()
    try:
        with span_in_trace(name, traceparent) as child:
            yield child
    finally:
        duration_s.record(time.monotonic() - started_s, attributes)
