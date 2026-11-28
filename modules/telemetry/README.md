# modules/telemetry

This module is how the platform reports what it does: one trace per run, the metrics of spec
section 16, and the trace and span IDs on every log line. Everything leaves over OTLP/HTTP
(spec section 6, point 25) to whatever `OTEL_EXPORTER_OTLP_ENDPOINT` names; when that is empty,
`setup_telemetry` does nothing and the process runs on OpenTelemetry's no-op providers.

Nothing below this module imports it. The runs module hears it through `StateChangeListener`
and `RunCreatedListener`, the worker loop and the segment runner through a constructor
argument each, and `core/logging` through the extra processors `configure_logging` takes. The
apps wire it all: `apps/platform.py` and each process's `main.py`.

- `setup_telemetry(service, namespace, endpoint, export_timeout_s)` installs the tracer, meter
  and logger providers and returns True, or returns False and does nothing when the endpoint is
  empty. The process is `service.name` (`api`, `scheduler`, `worker`, `segment`) and
  `SERVICE_NAMESPACE` is `service.namespace`, so each process shows once. Each provider
  exports to its own path under the endpoint, and httpx and psycopg are instrumented. The
  tracer samples through `ParentBased(NoLoneClientSpans())`: a query or HTTP call with no span
  around it, such as the scheduler polling every second, is not traced, so the traces left are
  the runs and the requests. SQLAlchemy
  is not instrumented: its instrumentation does not support 2.1 yet, and the psycopg one sees
  the same queries. FastAPI needs no instrumentation package: since 0.165 it traces its own
  requests on the installed provider and continues the caller's traceparent, which
  `tests/test_fastapi_trace.py` here checks. A process calls `setup_telemetry` once, before its
  first connection. Each export gives up after `OTEL_EXPORT_TIMEOUT_S` (one second by default).
  A process flushes its three signals one after another as it exits, so with the collector
  unreachable that exit takes about three seconds (one timeout per signal), not the exporters'
  own thirty.
- `current_traceparent()`, `new_root_traceparent()` and `continue_trace(traceparent)` move
  trace context in and out of the W3C traceparent strings a run row and a message carry.
  The API's submit route stores `current_traceparent()` on the run (the app hands it to the runs
  router as a callable), so the request and the run share a trace. `RunCreator` is given
  `new_root_traceparent`, so a run made without one (a cron run) starts a trace of its own
  under a short `run` span. `span_in_trace(name, traceparent)` opens a span in a run's trace
  and yields that span's own traceparent: the worker opens its `segment` span this way and
  hands the child what it yields as `TRACEPARENT`. `timed_span` is the same span that also
  records how long it was open; the worker wraps each segment in it, by pool.
- `NodeTracer` gives each node a `node <name>` span under the segment and records its
  duration. It is the segment runner's `NodeListener`. The span is not made current, because
  nodes run on LangGraph's threads and not on the one reading the stream, so an HTTP call a
  node makes sits under the segment span rather than the node's.
- `Metrics` holds the instruments and `build_metrics()` creates them: `dagrunner.runs.submitted`
  (by workflow and trigger), `dagrunner.run.events` (by event and the state it led to),
  `dagrunner.node.duration` (by workflow and node), `dagrunner.segment.duration` (by pool),
  `dagrunner.queue.wait`, `dagrunner.retries`, `dagrunner.llm.calls` and `dagrunner.llm.tokens`
  (by model, and tokens by direction), and `dagrunner.dead_lettered`. Durations are in seconds.
  The node and LLM metrics come from the segment child, which exports one point as it exits,
  so the dashboard counts LLM calls from the `llm_usage` log lines instead.
- `MetricsListener` counts runs created and events fired, a retry on each `schedule_retry`, and
  the queue wait the `claim` event's detail carries. It counts inside the transaction, so a
  change that rolls back afterwards has still counted; the state history is the record, a
  metric is a rate to watch.
- `trace_log_processor` adds `trace_id` and `span_id` to a line written inside a span, a
  remote one included, so the child's lines carry the worker's trace from the start.
  `LogRecordBridge` hands every line to OpenTelemetry's logs as well, which is how logs reach
  the collector. `log_processors(exporting=...)` gives a process both, the bridge first, and
  leaves the bridge out when `setup_telemetry` installed nothing.

| Name | Where |
| --- | --- |
| `setup_telemetry` | `services/setup_telemetry.py` |
| `NoLoneClientSpans` | `services/no_lone_client_spans.py` |
| `current_traceparent`, `new_root_traceparent`, `continue_trace`, `span_in_trace` | `services/trace_context.py` |
| `timed_span` | `services/timed_span.py` |
| `Metrics` | `dto/metrics_dto.py` |
| `build_metrics` | `services/build_metrics.py` |
| `MetricsListener` | `services/metrics_listener.py` |
| `NodeTracer` | `services/node_tracer.py` |
| `trace_log_processor` | `services/trace_log_processor.py` |
| `log_processors` | `services/log_processors.py` |
| `LogRecordBridge` | `services/log_record_bridge.py` |

A new metric is a field on `Metrics`, one line in `build_metrics`, and a listener (or a
caller above this module) that records on it.
