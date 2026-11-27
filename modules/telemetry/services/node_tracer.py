"""A span and a duration for each node a segment runs."""

from datetime import datetime

from opentelemetry import trace
from opentelemetry.trace import Span, StatusCode

from core.clock import Clock
from modules.runs import Run
from modules.telemetry.dto.metrics_dto import Metrics
from modules.telemetry.services.trace_context import TRACER


class NodeTracer:
    """Opens a `node <name>` span when a node starts and ends it when the node finishes.

    The segment runner calls it through its node listener protocol, so the runner never
    imports telemetry. A span opens in the context current at the start, which in the child
    is the worker's `segment` span. The span is not made current: nodes run on LangGraph's
    threads, not the one reading the stream. The duration is taken from the clock, as the
    step rows' times are.
    """

    def __init__(self, metrics: Metrics, clock: Clock) -> None:
        """Record durations on `metrics`, timed by `clock`."""
        self._metrics = metrics
        self._clock = clock
        # Keyed by node name, so a node fanned out several times in one step (one name, several
        # tasks at once) shares one entry: only the last start keeps its span, and the earlier
        # spans are never ended. Keying by task ID would lift that.
        self._open: dict[str, tuple[Span, datetime]] = {}

    def node_started(self, run: Run, node: str) -> None:
        """Open the node's span."""
        span = trace.get_tracer(TRACER).start_span(
            f"node {node}",
            attributes={
                "dagrunner.run_id": str(run.id),
                "dagrunner.workflow": run.workflow_name,
                "dagrunner.node": node,
            },
        )
        self._open[node] = (span, self._clock.now())

    def node_finished(self, run: Run, node: str, *, failed: bool) -> None:
        """End the node's span, as an error if the node failed, and record its duration.

        A finish this tracer did not see start records nothing: telemetry must never be
        what breaks a segment.
        """
        # LangGraph always streams a node's start before its finish, so this only guards
        # against a stream that breaks that; a missing span must not fail the segment.
        opened = self._open.pop(node, None)
        if opened is None:
            return
        span, started_at = opened
        if failed:
            span.set_status(StatusCode.ERROR)
        span.end()
        duration_s = (self._clock.now() - started_at).total_seconds()
        self._metrics.node_duration_s.record(
            duration_s, {"workflow": run.workflow_name, "node": node}
        )

    def close(self) -> None:
        """End, as errors, the spans of nodes that never finished, such as on a lost run."""
        for span, _ in self._open.values():
            span.set_status(StatusCode.ERROR, "the segment ended before the node finished")
            span.end()
        self._open.clear()
