"""Each log line is also handed to OpenTelemetry's logs, so it leaves over OTLP with the rest."""

import logging
from collections.abc import Iterator

import pytest
from opentelemetry import trace
from opentelemetry._logs import SeverityNumber
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from core.logging import bind_context, clear_context, configure_logging, setup_logger
from modules.telemetry.services.log_record_bridge import LogRecordBridge

logger = setup_logger("bridged")


@pytest.fixture
def records() -> Iterator[InMemoryLogRecordExporter]:
    """Log through the bridge into an in-memory exporter, and put the defaults back after."""
    exporter = InMemoryLogRecordExporter()
    configure_logging("INFO", [LogRecordBridge(records_provider(exporter))])
    yield exporter
    configure_logging()
    clear_context()


def test_a_line_becomes_a_log_record_with_its_fields(
    records: InMemoryLogRecordExporter, spans: InMemorySpanExporter
) -> None:
    """The event is the body, the level the severity, and the fields the attributes."""
    bind_context(run_id="r1")
    with trace.get_tracer(__name__).start_as_current_span("work") as span:
        logger.warning("slow", seconds=2.5, nodes=["a", "b"])
    (exported,) = records.get_finished_logs()
    record = exported.log_record
    assert (record.body, record.severity_text, record.severity_number) == (
        "slow",
        "warning",
        SeverityNumber.WARN,
    )
    assert record.trace_id == span.get_span_context().trace_id
    attributes = dict(record.attributes or {})
    assert (attributes["run_id"], attributes["seconds"], attributes["nodes"]) == (
        "r1",
        2.5,
        '["a", "b"]',
    )
    assert attributes["logger"] == "bridged"


def test_every_level_has_a_severity(records: InMemoryLogRecordExporter) -> None:
    """Each of structlog's levels maps to OpenTelemetry's severity of the same name."""
    configure_logging("DEBUG", [LogRecordBridge(records_provider(records))])
    logger.debug("line")
    logger.info("line")
    logger.warning("line")
    logger.error("line")
    logger.critical("line")
    assert [found.log_record.severity_number for found in records.get_finished_logs()] == [
        SeverityNumber.DEBUG,
        SeverityNumber.INFO,
        SeverityNumber.WARN,
        SeverityNumber.ERROR,
        SeverityNumber.FATAL,
    ]


def records_provider(exporter: InMemoryLogRecordExporter) -> LoggerProvider:
    """A logger provider that exports straight into `exporter`."""
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    return provider


def test_open_telemetry_s_own_lines_are_not_handed_back_to_it(
    records: InMemoryLogRecordExporter, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failing exporter's line is written to stdout but never queued for export again."""
    logging.getLogger("opentelemetry.exporter.otlp").warning("export failed")
    assert records.get_finished_logs() == ()
    assert '"export failed"' in capsys.readouterr().out
