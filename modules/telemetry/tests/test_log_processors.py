"""The structlog processors a process adds: the bridge only when telemetry exports."""

from modules.telemetry.services.log_processors import log_processors
from modules.telemetry.services.log_record_bridge import LogRecordBridge
from modules.telemetry.services.trace_log_processor import trace_log_processor


def test_exporting_hands_lines_to_the_bridge_then_adds_the_trace_ids() -> None:
    """With an endpoint, the bridge comes first, so the exported record carries the line as is."""
    bridge, trace_ids = log_processors(exporting=True)
    assert isinstance(bridge, LogRecordBridge)
    assert trace_ids is trace_log_processor


def test_without_export_only_the_trace_ids_are_added() -> None:
    """With no endpoint there is nothing to hand lines to."""
    assert log_processors(exporting=False) == [trace_log_processor]
