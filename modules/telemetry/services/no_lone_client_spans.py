"""The sampler that keeps a database query or HTTP call out of the traces unless it is in one."""

from collections.abc import Sequence

from opentelemetry.context import Context
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF, ALWAYS_ON, Sampler, SamplingResult
from opentelemetry.trace import Link, SpanKind
from opentelemetry.trace.span import TraceState
from opentelemetry.util.types import Attributes


class NoLoneClientSpans(Sampler):
    """Drops a client span that would start a trace of its own; samples every other root span.

    It is the root sampler under `ParentBased`, so a span with a parent follows its parent. The
    client spans are psycopg's queries and httpx's calls. Inside a request, a segment or a run
    they have a parent and are kept. Outside one, such as the scheduler's jobs polling every
    second or a worker's claim, each would be a one-span trace that buries the real ones.
    """

    def should_sample(
        self,
        parent_context: Context | None,
        trace_id: int,
        name: str,
        kind: SpanKind | None = None,
        attributes: Attributes = None,
        links: Sequence[Link] | None = None,
        trace_state: TraceState | None = None,
    ) -> SamplingResult:
        """Drop a lone client span; sample any other kind."""
        sampler = ALWAYS_OFF if kind is SpanKind.CLIENT else ALWAYS_ON
        return sampler.should_sample(
            parent_context, trace_id, name, kind, attributes, links, trace_state
        )

    def get_description(self) -> str:
        """Name the sampler, as OpenTelemetry's own samplers do."""
        return "NoLoneClientSpans"
