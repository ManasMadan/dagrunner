"""Trace context as W3C traceparent strings, the form a run row and a message header carry.

One trace per run (spec section 16): the API stores the request's context on the run, a run
created without one gets a root of its own, and every segment continues the stored context.
"""

from collections.abc import Generator
from contextlib import contextmanager

from opentelemetry import context, trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

TRACEPARENT = "traceparent"
TRACER = "dagrunner"
_PROPAGATOR = TraceContextTextMapPropagator()


def current_traceparent() -> str | None:
    """Return the traceparent of the span open now, or None when there is none."""
    carrier: dict[str, str] = {}
    _PROPAGATOR.inject(carrier)
    return carrier.get(TRACEPARENT)


def new_root_traceparent() -> str | None:
    """Start a new trace under a short `run` span and return its traceparent.

    It starts from an empty context, so a run made inside some other span (a cron tick, say)
    still gets a trace of its own. With no tracer provider installed it returns None.
    """
    span = trace.get_tracer(TRACER).start_span("run", context=context.Context())
    span.end()
    carrier: dict[str, str] = {}
    _PROPAGATOR.inject(carrier, context=trace.set_span_in_context(span))
    return carrier.get(TRACEPARENT)


@contextmanager
def continue_trace(traceparent: str | None) -> Generator[None]:
    """Open the block in the trace `traceparent` names; spans inside become its children.

    With no traceparent the block starts from an empty context, so its spans start a new
    trace rather than joining whatever span happened to be open.
    """
    carrier = {} if traceparent is None else {TRACEPARENT: traceparent}
    token = context.attach(_PROPAGATOR.extract(carrier, context=context.Context()))
    try:
        yield
    finally:
        context.detach(token)


@contextmanager
def span_in_trace(name: str, traceparent: str | None) -> Generator[str | None]:
    """Open span `name` in the trace `traceparent` names, yielding the span's own traceparent.

    The worker opens its `segment` span this way and hands the child what it yields, so the
    child's node spans sit under the segment.
    """
    with (
        continue_trace(traceparent),
        trace.get_tracer(TRACER).start_as_current_span(name),
    ):
        yield current_traceparent()
