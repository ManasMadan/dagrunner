"""The structlog processors a process passes to `configure_logging`."""

from opentelemetry._logs import get_logger_provider
from structlog.typing import Processor

from modules.telemetry.services.log_record_bridge import LogRecordBridge
from modules.telemetry.services.trace_log_processor import trace_log_processor


def log_processors(*, exporting: bool) -> list[Processor]:
    """Trace IDs on every line, and, when telemetry exports, the bridge to OpenTelemetry's logs.

    `exporting` is what `setup_telemetry` returned. With no endpoint there is no logger
    provider to hand lines to, so the bridge is left out rather than kept as a no-op. The bridge
    runs before the trace IDs are added: the record takes them from the context itself, and
    its attributes stay the line's own fields.
    """
    trace_ids: list[Processor] = [trace_log_processor]
    if not exporting:
        return trace_ids
    return [LogRecordBridge(get_logger_provider()), *trace_ids]
