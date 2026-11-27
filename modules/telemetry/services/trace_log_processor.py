"""The structlog processor that puts the current trace and span IDs on a log line."""

from opentelemetry import trace
from structlog.typing import EventDict


def trace_log_processor(logger: object, method_name: str, event_dict: EventDict) -> EventDict:
    """Add `trace_id` and `span_id` when the line is written inside a span (spec section 16).

    A remote context counts: the segment child writes its lines with the IDs the worker
    handed it before it opens a span of its own.
    """
    span_context = trace.get_current_span().get_span_context()
    if span_context.is_valid:
        event_dict["trace_id"] = trace.format_trace_id(span_context.trace_id)
        event_dict["span_id"] = trace.format_span_id(span_context.span_id)
    return event_dict
