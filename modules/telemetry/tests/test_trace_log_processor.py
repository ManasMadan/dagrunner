"""Log lines written inside a span name its trace and span."""

from collections.abc import Iterator

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import TypeAdapter

from core.logging import configure_logging, setup_logger
from modules.telemetry.services.trace_log_processor import trace_log_processor

LINE = TypeAdapter(dict[str, object])
logger = setup_logger(__name__)


@pytest.fixture(autouse=True)
def with_the_processor() -> Iterator[None]:
    """Log with the trace processor, as a process does, and put the default back after."""
    configure_logging("INFO", [trace_log_processor])
    yield
    configure_logging()


def last_line(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    """The last line written to stdout, parsed."""
    return LINE.validate_json(capsys.readouterr().out.strip().splitlines()[-1])


def test_log_lines_inside_a_span_carry_its_trace_and_span_ids(
    capsys: pytest.CaptureFixture[str], spans: InMemorySpanExporter
) -> None:
    """The IDs are the span's, in the hex form a trace viewer shows."""
    with trace.get_tracer(__name__).start_as_current_span("work") as span:
        logger.info("inside")
    line = last_line(capsys)
    context = span.get_span_context()
    assert (line["trace_id"], line["span_id"]) == (
        f"{context.trace_id:032x}",
        f"{context.span_id:016x}",
    )


def test_a_line_outside_any_span_has_no_ids(
    capsys: pytest.CaptureFixture[str], spans: InMemorySpanExporter
) -> None:
    """With no span there is nothing to name, so the fields are left out."""
    logger.info("outside")
    line = last_line(capsys)
    assert "trace_id" not in line
    assert "span_id" not in line
