"""Small graphs and fakes the node helper tests run on, with LangGraph's in-memory saver."""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import NoReturn, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.func import task
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, StateSnapshot

from core.types import RunId, TenantId
from modules.graph.dto.segment_binding_dto import SegmentBinding
from modules.graph.services.report_progress import report_progress
from modules.graph.services.request_approval import request_approval
from modules.runs import Progress

RUN = RunId(uuid.UUID("01900000-0000-7000-8000-000000000001"))
TENANT = TenantId("tenant-a")
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


class Sketch(TypedDict, total=False):
    """The state of the test graphs: what ran, and who approved."""

    ran: list[str]
    approved_by: str


class Node(Protocol):
    """A graph node: a function of the state that returns an update."""

    def __call__(self, state: Sketch) -> Sketch:
        """Run the node."""
        ...


class Compiled(Protocol):
    """The part of a compiled graph the tests use, with LangGraph's loose types pinned."""

    def invoke(self, input: Sketch | Command[str], config: RunnableConfig) -> object:
        """Run the graph until it ends or pauses."""
        ...

    def get_state(self, config: RunnableConfig) -> StateSnapshot:
        """Read the latest checkpoint of a thread."""
        ...


class Builder(Protocol):
    """The part of LangGraph's `StateGraph` the tests use."""

    def add_node(self, node: str, action: Node) -> object:
        """Add a named node."""
        ...

    def add_edge(self, start_key: str, end_key: str) -> object:
        """Add an edge."""
        ...

    def compile(self, checkpointer: InMemorySaver) -> Compiled:
        """Compile the graph against a checkpointer."""
        ...


@dataclass
class FixedClock:
    """A clock that always says `NOW`."""

    def now(self) -> datetime:
        """Return `NOW`."""
        return NOW


@dataclass
class KeptProgress:
    """A progress sink that keeps every report, so a test can read them back."""

    reports: list[Progress] = field(default_factory=list[Progress])

    def record(self, progress: Progress) -> None:
        """Keep the report."""
        self.reports.append(progress)


def never_exit(code: int) -> NoReturn:
    """Stand in for the process exit in tests that must not reach it."""
    raise AssertionError(code)


def binding(
    *,
    workflow: str = "wf",
    node_attempts: Mapping[str, int] | None = None,
    faults: frozenset[str] = frozenset(),
    progress: KeptProgress | None = None,
    exit: Callable[[int], NoReturn] = never_exit,
) -> SegmentBinding:
    """Build a binding for `RUN`, with whatever a test sets."""
    return SegmentBinding(
        run_id=RUN,
        tenant_id=TENANT,
        workflow=workflow,
        node_attempts=node_attempts or {},
        faults=faults,
        progress=progress or KeptProgress(),
        clock=FixedClock(),
        exit=exit,
    )


def thread() -> RunnableConfig:
    """Return the config for a new thread."""
    return {"configurable": {"thread_id": str(uuid.uuid4())}}


def sketch_graph() -> Builder:
    """Start a graph over the `Sketch` state."""
    return StateGraph(Sketch)


def run_one_node[T](name: str, body: Callable[[], T], *, in_task: bool = False) -> T:
    """Run a graph of one node called `name` that calls `body`, and return what `body` gave.

    With `in_task`, the node calls `body` inside a LangGraph task instead of directly.
    """
    seen: list[T] = []

    @task
    def inner() -> T:
        return body()

    def node(state: Sketch) -> Sketch:
        seen.append(inner().result() if in_task else body())
        return {}

    builder = sketch_graph()
    builder.add_node(name, node)
    builder.add_edge(START, name)
    builder.add_edge(name, END)
    builder.compile(checkpointer=InMemorySaver()).invoke({}, thread())
    return seen[0]


def record(name: str) -> Node:
    """Return a node that appends its own name to `ran`."""

    def node(state: Sketch) -> Sketch:
        return {"ran": [*state.get("ran", []), name]}

    return node


def gate(state: Sketch) -> Sketch:
    """Ask for approval of a draft and keep who approved it."""
    decision = request_approval({"draft": "hi"})
    return {"approved_by": decision["decided_by"]}


def plain() -> Builder:
    """Build a -> b, with no gate."""
    builder = sketch_graph()
    builder.add_node("a", record("a"))
    builder.add_node("b", record("b"))
    builder.add_edge(START, "a")
    builder.add_edge("a", "b")
    builder.add_edge("b", END)
    return builder


def gated() -> Builder:
    """Build a -> gate -> c, where gate asks for approval."""
    builder = sketch_graph()
    builder.add_node("a", record("a"))
    builder.add_node("gate", gate)
    builder.add_node("c", record("c"))
    builder.add_edge(START, "a")
    builder.add_edge("a", "gate")
    builder.add_edge("gate", "c")
    builder.add_edge("c", END)
    return builder


def work(state: Sketch) -> Sketch:
    """Report progress once, then record itself."""
    report_progress(1, 1, "all of it")
    return record("work")(state)


def reporting() -> Builder:
    """Build one node, work, that reports progress."""
    builder = sketch_graph()
    builder.add_node("work", work)
    builder.add_edge(START, "work")
    builder.add_edge("work", END)
    return builder


def two_gates() -> Builder:
    """Build a -> (gate, gate_too in one step), where both ask for approval."""
    builder = sketch_graph()
    builder.add_node("a", record("a"))
    builder.add_node("gate", gate)
    builder.add_node("gate_too", gate)
    builder.add_edge(START, "a")
    builder.add_edge("a", "gate")
    builder.add_edge("a", "gate_too")
    builder.add_edge("gate", END)
    builder.add_edge("gate_too", END)
    return builder


def asking(name: str) -> Node:
    """Return a node that asks for approval and appends `name=` and the response to `ran`."""

    def node(state: Sketch) -> Sketch:
        decision = request_approval({"ask": name})
        return {"ran": [*state.get("ran", []), f"{name}={decision['response']}"]}

    return node


def asks_twice() -> Builder:
    """Build first -> second, where each asks for approval with its own name."""
    builder = sketch_graph()
    builder.add_node("first", asking("first"))
    builder.add_node("second", asking("second"))
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    return builder
