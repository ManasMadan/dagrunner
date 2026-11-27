# core/logging

Every process logs JSON to stdout, one event per line. Each line has `event`, `level`, `logger`
and a UTC ISO `timestamp`, plus whatever was passed with the event. An exception logged with
`logger.exception(...)` comes out as structured data under `exception`.

A module gets its logger with `logger = setup_logger(__name__)`. A process calls
`configure_logging(settings.log_level)` once at start; lines below that level are dropped. Until
it does, the level is `INFO`. A logger made at import follows that later call, because it asks
structlog for a fresh logger each time it logs. For the same reason it writes to whatever
`sys.stdout` is at that moment, so a redirected or captured stdout sees every line.

`configure_logging(level, extra_processors)` also takes structlog processors to run on every
line just before it is rendered. That is how a process adds the trace and span IDs and hands
its lines to the log exporter from `modules/telemetry`, without this package importing it.

`bind_context(run_id=..., tenant_id=..., node=...)` adds fields to every line logged after it in
the current context, and `clear_context()` drops them. The fields are held in context variables,
so where they reach depends on how the context travels:

- They reach a LangGraph node, which runs on a thread from LangChain's executor; that executor
  copies the context into the thread.
- They do not reach a plain `threading.Thread`, which starts with an empty context, or a child
  process. A child binds its own fields.

The worker handles one message at a time on one thread, so it calls `clear_context()` for each
message before binding that run's fields; otherwise one run's IDs would stay on the next run's
lines.
