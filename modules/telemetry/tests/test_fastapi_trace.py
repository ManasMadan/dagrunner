"""FastAPI traces its own requests, so the API needs no instrumentation package.

FastAPI 0.165 opens a server span per request on whatever tracer provider is installed and
continues the caller's `traceparent`. The API's submit route relies on that to store the
request's trace on the run, and this test is what notices if a FastAPI upgrade stops doing it.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import TypeAdapter

from modules.telemetry.services.trace_context import current_traceparent
from tests.support.telemetry import finished, trace_id_of, trace_of

CALLER = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"


def test_a_route_runs_in_the_callers_trace(spans: InMemorySpanExporter) -> None:
    """A request carrying a traceparent reaches the route inside a span of that trace."""
    app = FastAPI()

    @app.get("/trace")
    def where() -> str | None:
        return current_traceparent()

    response = TestClient(app).get("/trace", headers={"traceparent": CALLER})
    answer = TypeAdapter(str).validate_json(response.content)
    assert trace_id_of(answer) == trace_id_of(CALLER)
    assert trace_of(finished(spans)["GET /trace"]) == trace_id_of(CALLER)
