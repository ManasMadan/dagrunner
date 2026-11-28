"""Tiny LangGraph graphs that the contract tests run against a real Postgres."""

import itertools
import operator
import os
import threading
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Annotated, Literal, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.config import get_config
from langgraph.func import task
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, StateSnapshot, interrupt

type Mode = Literal["finish", "block", "exit_in_last"]


class Decision(TypedDict):
    """What a human sends back to a paused gate."""

    decision: str


class Ran(TypedDict, total=False):
    """State that records which nodes ran, in order."""

    ran: Annotated[list[str], operator.add]
    decision: Decision
    unit_pid: int


class Named(TypedDict, total=False):
    """State that records the checkpoint namespace seen inside a node and inside its task."""

    ns_in_node: str
    ns_in_task: str


class Node[S](Protocol):
    """A graph node: a function of the state that returns an update."""

    def __call__(self, state: S) -> S:
        """Run the node."""
        ...


class Graph[S](Protocol):
    """The part of a compiled LangGraph graph the tests use, with LangGraph's loose types pinned."""

    def stream(
        self,
        input: S | Command[object] | None,
        config: RunnableConfig,
        *,
        stream_mode: Literal["values", "tasks"] = ...,
        interrupt_before: Sequence[str] | None = ...,
        interrupt_after: Sequence[str] | None = ...,
        durability: Literal["sync", "async", "exit"] | None = ...,
    ) -> Iterator[object]:
        """Run the graph, yielding what `stream_mode` asks for."""
        ...

    def get_state(self, config: RunnableConfig) -> StateSnapshot:
        """Read the latest checkpoint of a thread."""
        ...


class Builder[S](Protocol):
    """The part of LangGraph's `StateGraph` the tests use."""

    def add_node(self, node: str, action: Node[S]) -> object:
        """Add a named node."""
        ...

    def add_edge(self, start_key: str | list[str], end_key: str) -> object:
        """Add an edge; a list of start nodes waits for all of them."""
        ...

    def add_conditional_edges(
        self, source: str, path: Callable[[S], str], path_map: list[str]
    ) -> object:
        """Add an edge whose target `path` picks at run time."""
        ...

    def compile(self, checkpointer: PostgresSaver) -> Graph[S]:
        """Compile the graph against a checkpointer."""
        ...


def ran_builder() -> Builder[Ran]:
    """Start a graph over the `Ran` state."""
    return StateGraph(Ran)


def named_builder() -> Builder[Named]:
    """Start a graph over the `Named` state."""
    return StateGraph(Named)


def record(name: str) -> Node[Ran]:
    """Return a node that appends its own name to `ran`."""

    def node(state: Ran) -> Ran:
        return {"ran": [name]}

    return node


def append_line(path: Path) -> None:
    """Append one line to a file, so a test can count runs across processes."""
    with path.open("a") as file:
        file.write("ran\n")


def chain(names: list[str], nodes: dict[str, Node[Ran]], saver: PostgresSaver) -> Graph[Ran]:
    """Compile `nodes` into a straight line through `names`."""
    builder = ran_builder()
    for name in names:
        builder.add_node(name, nodes[name])
    builder.add_edge(START, names[0])
    for first, second in itertools.pairwise(names):
        builder.add_edge(first, second)
    builder.add_edge(names[-1], END)
    return builder.compile(checkpointer=saver)


def abc(saver: PostgresSaver) -> Graph[Ran]:
    """Build a -> b -> c, where each node records itself."""
    return chain(["a", "b", "c"], {name: record(name) for name in "abc"}, saver)


def gated(saver: PostgresSaver) -> Graph[Ran]:
    """Build a -> gate -> c, where gate pauses for a decision and stores it."""

    def gate(state: Ran) -> Ran:
        decision = interrupt({"draft": "hi"}, response_schema=Decision)
        return {"decision": decision}

    return chain(["a", "gate", "c"], {"a": record("a"), "gate": gate, "c": record("c")}, saver)


def looped_gate(saver: PostgresSaver, failures: list[str]) -> Graph[Ran]:
    """Build gate -> gate -> end: one gate node that pauses on each of its two visits.

    The first visit raises once after it is approved, while `failures` holds an entry.
    """

    def gate(state: Ran) -> Ran:
        interrupt({"visit": len(state.get("ran", [])) + 1})
        if failures:
            raise RuntimeError(failures.pop())
        return {"ran": ["gate"]}

    def again(state: Ran) -> str:
        return "gate" if len(state.get("ran", [])) < 2 else END

    builder = ran_builder()
    builder.add_node("gate", gate)
    builder.add_edge(START, "gate")
    builder.add_conditional_edges("gate", again, ["gate", END])
    return builder.compile(checkpointer=saver)


def fan(saver: PostgresSaver, seen: list[tuple[str, str]]) -> Graph[Ran]:
    """Build a -> (b, c in one step) -> d; b calls the task `unit` and d raises."""

    @task
    def unit() -> str:
        seen.append(("body", "unit"))
        return "done"

    def body(name: str) -> Node[Ran]:
        def node(state: Ran) -> Ran:
            seen.append(("body", name))
            if name == "b":
                unit().result()
            if name == "d":
                message = "d always fails"
                raise RuntimeError(message)
            return {"ran": [name]}

        return node

    builder = ran_builder()
    for name in "abcd":
        builder.add_node(name, body(name))
    builder.add_edge(START, "a")
    builder.add_edge("a", "b")
    builder.add_edge("a", "c")
    builder.add_edge(["b", "c"], "d")
    builder.add_edge("d", END)
    return builder.compile(checkpointer=saver)


def named(saver: PostgresSaver) -> Graph[Named]:
    """Build one node, send, that records the checkpoint namespace there and in its task."""

    @task
    def namespace_in_task() -> str:
        return current_namespace()

    def send(state: Named) -> Named:
        return {"ns_in_node": current_namespace(), "ns_in_task": namespace_in_task().result()}

    builder = named_builder()
    builder.add_node("send", send)
    builder.add_edge(START, "send")
    builder.add_edge("send", END)
    return builder.compile(checkpointer=saver)


def current_namespace() -> str:
    """Read the checkpoint namespace of whatever LangGraph is running right now."""
    namespace: object = get_config().get("configurable", {}).get("checkpoint_ns")
    if not isinstance(namespace, str):
        message = f"checkpoint_ns is not a string: {namespace!r}"
        raise TypeError(message)
    return namespace


def counted(folder: Path, name: str) -> Node[Ran]:
    """Return a node that writes one line to the file named after it each time it runs."""

    def node(state: Ran) -> Ran:
        append_line(folder / name)
        return {"ran": [name]}

    return node


def killable(saver: PostgresSaver, folder: Path, mode: Mode = "finish") -> Graph[Ran]:
    """Build a -> slow -> c, writing one line per run of each node and of the task `unit`.

    `unit` returns the ID of the process that ran it, and `slow` stores that in the state.
    With `mode="block"`, `slow` waits forever once `unit` has returned, so a test can kill it.
    """

    @task
    def unit() -> int:
        append_line(folder / "unit")
        return os.getpid()

    def slow(state: Ran) -> Ran:
        append_line(folder / "slow")
        unit_pid = unit().result()
        if mode == "block":
            threading.Event().wait()
        return {"ran": ["slow"], "unit_pid": unit_pid}

    nodes = {"a": counted(folder, "a"), "slow": slow, "c": counted(folder, "c")}
    return chain(["a", "slow", "c"], nodes, saver)


def stepped(saver: PostgresSaver, folder: Path, mode: Mode = "finish") -> Graph[Ran]:
    """Build a -> work -> last, where work calls the tasks `first` and `second`.

    With `mode="exit_in_last"`, `last` ends the process as soon as it starts.
    """

    @task
    def first() -> None:
        append_line(folder / "first")

    @task
    def second() -> None:
        append_line(folder / "second")

    def work(state: Ran) -> Ran:
        append_line(folder / "work")
        first().result()
        second().result()
        return {"ran": ["work"]}

    def last(state: Ran) -> Ran:
        append_line(folder / "last")
        if mode == "exit_in_last":
            os._exit(1)
        return {"ran": ["last"]}

    nodes = {"a": counted(folder, "a"), "work": work, "last": last}
    return chain(["a", "work", "last"], nodes, saver)
