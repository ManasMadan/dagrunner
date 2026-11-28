"""Setting telemetry up: nothing without an endpoint, all three signals over OTLP/HTTP with one.

OpenTelemetry's providers and instrumentation are set once per process, so the cases that set
them run in a child process of their own.
"""

import subprocess
import sys
import time

import pytest
from opentelemetry import metrics, trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

from modules.telemetry.services.setup_telemetry import setup_telemetry
from tests.support.collector import Collector

CHILD_TIMEOUT_S = 60.0
# An address no route answers, so every export waits out its timeout.
UNROUTABLE = "http://10.255.255.1:4318"
# One one-second timeout per signal is about 3 s; the bound leaves room for a slow machine.
UNROUTABLE_EXIT_S = 6.0
CHILD = """
import sys
from opentelemetry import metrics, trace
from opentelemetry._logs import get_logger, LogRecord
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from modules.telemetry.services.setup_telemetry import setup_telemetry

assert setup_telemetry("api", "dagrunner-test", sys.argv[1], 1.0) is True
provider = trace.get_tracer_provider()
assert isinstance(provider, TracerProvider)
assert provider.resource.attributes["service.name"] == "api"
assert provider.resource.attributes["service.namespace"] == "dagrunner-test"
assert HTTPXClientInstrumentor().is_instrumented_by_opentelemetry
assert PsycopgInstrumentor().is_instrumented_by_opentelemetry
trace.get_tracer("t").start_span("s").end()
metrics.get_meter("m").create_counter("c").add(1)
get_logger("l").emit(LogRecord(body="x"))
from core.logging import configure_logging, setup_logger
from modules.telemetry.services.log_processors import log_processors
configure_logging("INFO", log_processors(exporting=True))
setup_logger("child").info("bridged")
"""


@pytest.mark.parametrize("endpoint", [None, ""])
def test_setup_with_no_endpoint_exports_nothing(endpoint: str | None) -> None:
    """It says it installed nothing, and no provider is installed or library instrumented."""
    tracer_provider, meter_provider = trace.get_tracer_provider(), metrics.get_meter_provider()
    assert setup_telemetry("api", "dagrunner-test", endpoint, 1.0) is False
    assert trace.get_tracer_provider() is tracer_provider
    assert metrics.get_meter_provider() is meter_provider
    assert not HTTPXClientInstrumentor().is_instrumented_by_opentelemetry


def test_with_an_endpoint_traces_metrics_and_logs_leave_over_otlp_http(
    collector: Collector,
) -> None:
    """Each signal goes to its own path under the endpoint, flushed as the process exits."""
    subprocess.run(
        [sys.executable, "-c", CHILD, collector.url], check=True, timeout=CHILD_TIMEOUT_S
    )
    assert collector.paths == {"/v1/traces", "/v1/metrics", "/v1/logs"}


def test_a_process_with_an_unreachable_collector_still_exits_promptly() -> None:
    """Each signal's flush gives up after the export timeout, so exiting takes seconds, not 30."""
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-c", CHILD, UNROUTABLE],
        check=True,
        timeout=CHILD_TIMEOUT_S,
        capture_output=True,
        text=True,
    )
    assert time.monotonic() - started < UNROUTABLE_EXIT_S
    # The exporters' failures are logged as the same JSON as every other line, not as text.
    assert done.stderr == ""
    assert all(line.startswith("{") for line in done.stdout.splitlines())
