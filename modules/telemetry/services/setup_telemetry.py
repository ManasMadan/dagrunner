"""Install OpenTelemetry for a process: traces, metrics and logs over OTLP/HTTP."""

from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased

from modules.telemetry.services.no_lone_client_spans import NoLoneClientSpans


def setup_telemetry(
    service: str, namespace: str, endpoint: str | None, export_timeout_s: float
) -> bool:
    """Export this process's traces, metrics and logs to `endpoint` as `service` in `namespace`.

    Returns whether it installed anything. It does nothing when the endpoint is empty, so a
    process without a collector runs on OpenTelemetry's no-op providers. Otherwise each signal
    goes to its own OTLP/HTTP path under the endpoint (spec section 6, point 25), and httpx
    and psycopg are instrumented. SQLAlchemy is not: its instrumentation does not support 2.1
    yet, and the psycopg one sees the same queries. FastAPI needs nothing: since 0.165 it
    traces its own requests on the installed provider. A process calls this once, before it
    opens a connection, so the instrumentation is in place for every one. A query or call made
    outside any span is not traced (`NoLoneClientSpans`).

    The process is `service.name` (api, scheduler, worker, segment) and the deployment is
    `service.namespace`, so each process shows once under its own name.

    Each provider flushes when the process exits, and each export gives up after
    `export_timeout_s`. A segment child exits once per segment while its worker waits, so with
    the collector down a short timeout keeps that wait to one timeout per signal rather than
    the exporters' own ten seconds each.
    """
    if not endpoint:
        return False
    base = endpoint.rstrip("/")
    resource = Resource.create({"service.name": service, "service.namespace": namespace})
    tracer_provider = TracerProvider(resource=resource, sampler=ParentBased(NoLoneClientSpans()))
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(f"{base}/v1/traces", timeout=export_timeout_s))
    )
    trace.set_tracer_provider(tracer_provider)
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(f"{base}/v1/metrics", timeout=export_timeout_s)
    )
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(f"{base}/v1/logs", timeout=export_timeout_s))
    )
    set_logger_provider(logger_provider)
    HTTPXClientInstrumentor().instrument()
    PsycopgInstrumentor().instrument()
    return True
