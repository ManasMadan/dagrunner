"""Helpers the ticket_triage tests share."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NoReturn, Protocol, TypeIs
from uuid import UUID

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph
from pydantic import TypeAdapter

from core.types import JsonObject, RunId, TenantId
from modules.graph.dto.segment_binding_dto import SegmentBinding
from modules.runs import Progress

DELIVERIES = TypeAdapter(list[dict[str, object]])
RUN = RunId(uuid.UUID("01900000-0000-7000-8000-0000000000aa"))
OUTAGE: JsonObject = {"ticket": {"subject": "Help", "description": "total outage since 9am"}}
INVOICE: JsonObject = {
    "ticket": {"subject": "Invoice", "description": "how do I change my invoice email"}
}


@dataclass(frozen=True, slots=True)
class ExternalService:
    """The external service a test is talking to."""

    url: str

    def deliveries(self) -> list[dict[str, object]]:
        """List what the service has stored, in the order it arrived."""
        return DELIVERIES.validate_json(httpx.get(f"{self.url}/deliveries").content)


class Crashed(Exception):
    """Stands in for the process ending at a fault point."""


def crash(code: int) -> NoReturn:
    """End the 'process' the way a test can see: by raising."""
    raise Crashed(code)


class FixedClock:
    """A clock that always says the same time."""

    def now(self) -> datetime:
        """Return the fixed time."""
        return datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


class Ignored:
    """A progress sink that drops every report; triage reports none."""

    def record(self, progress: Progress) -> None:
        """Drop the report."""


def binding(
    node_attempts: dict[str, int] | None = None,
    faults: frozenset[str] = frozenset(),
    exit: Callable[[int], NoReturn] = crash,
) -> SegmentBinding:
    """Bind `RUN` as the ticket_triage run, with whatever a test sets."""
    return SegmentBinding(
        run_id=RUN,
        tenant_id=TenantId("tenant-a"),
        workflow="ticket_triage",
        node_attempts=node_attempts or {},
        faults=faults,
        progress=Ignored(),
        clock=FixedClock(),
        exit=exit,
    )


class Compiled(Protocol):
    """The part of a compiled graph the tests use, with LangGraph's loose types pinned."""

    def invoke(self, input: JsonObject | None, config: RunnableConfig) -> object:
        """Run the graph until it ends or pauses; `None` carries on from the checkpoint."""
        ...


class Compilable(Protocol):
    """The part of an uncompiled graph the tests use."""

    def compile(self, checkpointer: InMemorySaver) -> Compiled:
        """Compile the graph against a checkpointer."""
        ...


def is_graph(value: object) -> TypeIs[Compilable]:
    """Tell whether a builder returned an uncompiled graph."""
    return isinstance(value, StateGraph)


def compiled(build: Callable[[], object]) -> Compiled:
    """Compile what `build` returns with an in-memory saver."""
    graph = build()
    assert is_graph(graph)
    return graph.compile(checkpointer=InMemorySaver())


def thread(*callbacks: BaseCallbackHandler) -> RunnableConfig:
    """Return the config for a new thread, with callbacks that every LLM call inside reaches."""
    return {"configurable": {"thread_id": str(uuid.uuid4())}, "callbacks": list(callbacks)}


class Prompts(BaseCallbackHandler):
    """Keeps the first line of every prompt a chat model is sent, to count the LLM calls."""

    def __init__(self) -> None:
        """Start with no prompts seen."""
        super().__init__()
        self.first_lines: list[str] = []

    def on_chat_model_start(
        self,
        serialized: dict[str, object],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, object] | None = None,
        **kwargs: object,
    ) -> None:
        """Keep the first line of each prompt's first message."""
        self.first_lines.extend(prompt[0].text.partition("\n")[0] for prompt in messages)
