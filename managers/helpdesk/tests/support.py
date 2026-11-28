"""Helpers the helpdesk tests share: a fake helpdesk that takes deliveries, and graph helpers."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal, NoReturn, Protocol, TypeIs

from fastapi import FastAPI, Header, HTTPException
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph
from pydantic import BaseModel

from core.types import JsonObject, RunId, TenantId
from modules.graph.dto.segment_binding_dto import SegmentBinding
from modules.runs import Progress

RUN = RunId(uuid.UUID("01900000-0000-7000-8000-0000000000bb"))


def ticket_input(subject: str, description: str, ticket_id: str = "T-1001") -> JsonObject:
    """Return a run's input for a ticket from `ana`."""
    return {
        "ticket": {
            "id": ticket_id,
            "customer": "ana",
            "subject": subject,
            "description": description,
        }
    }


QUESTION = ticket_input("How do I export my data?", "I need all my projects as CSV for our audit.")
BILLING = ticket_input("Refund", "I was charged twice for November.")


class DeliveryBody(BaseModel):
    """The body of a delivery, as the helpdesk takes it."""

    ticket_id: str
    kind: Literal["acknowledgement", "reply"]
    body: str
    resolution: Literal["answered", "open", "closed"] | None
    decided_by: str | None


class Delivery(BaseModel):
    """A delivery the fake took: its key, its body and its answer's ID."""

    delivery_id: str
    key: str
    received_at: str
    body: DeliveryBody


def fake_helpdesk(
    tickets: frozenset[str] = frozenset({"T-1001"}),
) -> tuple[FastAPI, list[Delivery]]:
    """Build an app that speaks the helpdesk's delivery protocol, and the list it stores into.

    A repeated key gets the first delivery back with `duplicate: true`; an unknown ticket is a 404.
    """
    app = FastAPI()
    stored: list[Delivery] = []

    @app.post("/deliveries")
    def deliver(body: DeliveryBody, idempotency_key: Annotated[str, Header()]) -> JsonObject:
        """Store the delivery once per key."""
        if body.ticket_id not in tickets:
            raise HTTPException(404)
        first = next((d for d in stored if d.key == idempotency_key), None)
        duplicate = first is not None
        if first is None:
            first = Delivery(
                delivery_id=str(uuid.uuid7()),
                key=idempotency_key,
                received_at=datetime.now(UTC).isoformat(),
                body=body,
            )
            stored.append(first)
        return {
            "delivery_id": first.delivery_id,
            "key": first.key,
            "received_at": first.received_at,
            "duplicate": duplicate,
        }

    return app, stored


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
    """A progress sink that drops every report; helpdesk reports none."""

    def record(self, progress: Progress) -> None:
        """Drop the report."""


def binding(
    faults: frozenset[str] = frozenset(), node_attempts: dict[str, int] | None = None
) -> SegmentBinding:
    """Bind `RUN` as the helpdesk run, with whatever faults and attempts a test sets."""
    return SegmentBinding(
        run_id=RUN,
        tenant_id=TenantId("acme"),
        workflow="helpdesk",
        node_attempts=node_attempts or {},
        faults=faults,
        progress=Ignored(),
        clock=FixedClock(),
        exit=crash,
    )


class Compiled(Protocol):
    """The part of a compiled graph the tests use, with LangGraph's loose types pinned."""

    def invoke(self, input: object, config: RunnableConfig) -> object:
        """Run the graph until it ends or pauses."""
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


def thread() -> RunnableConfig:
    """Return the config for a new thread."""
    return {"configurable": {"thread_id": str(uuid.uuid4())}}
