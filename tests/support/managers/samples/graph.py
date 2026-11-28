"""Small sample graphs that tests across the platform share. Their settings files are in
`tests/support/workflows`, and `tests/support/registration.py` registers them.

Every node appends its own name to `ran`, so a test reads which nodes ran, in order, from the
final state. Inputs start as `{"ran": []}` plus whatever a graph's knobs need.
"""

import itertools
import operator
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Protocol, TypedDict

from langgraph.func import task
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from core.logging import setup_logger
from core.types import JsonObject
from modules.graph.services.report_progress import report_progress
from modules.graph.services.run_context import run_context
from modules.workflows import workflow

logger = setup_logger(__name__)

APPROVAL_PAYLOAD: JsonObject = {"question": "carry on?"}


class Decision(TypedDict, total=False):
    """What a paused gate is resumed with."""

    decision: str
    decided_by: str
    comment: str | None
    response: JsonObject | None


class Sample(TypedDict, total=False):
    """The state of every sample graph."""

    ran: Annotated[list[str], operator.add]
    wait_s: float
    attempts_file: str
    succeed_on_attempt: int
    decision: Decision
    scores: list[float]
    items: list[str]


class TypedInput(TypedDict):
    """The input of the `typed` sample, which declares it: a list to record into and a count."""

    ran: list[str]
    count: int


class Node(Protocol):
    """A graph node: a function of the state that returns an update."""

    def __call__(self, state: Sample) -> Sample:
        """Run the node."""
        ...


class Builder(Protocol):
    """The part of LangGraph's `StateGraph` the samples use, with its loose types pinned."""

    def add_node(self, node: str, action: Node) -> object:
        """Add a named node."""
        ...

    def add_edge(self, start_key: str | list[str], end_key: str) -> object:
        """Add an edge; a list of start nodes waits for all of them."""
        ...

    def add_conditional_edges(
        self, source: str, path: Callable[[Sample], list[Send]], path_map: list[str]
    ) -> object:
        """Add an edge whose targets `path` picks at run time, here with `Send`."""
        ...


def sample_graph() -> Builder:
    """Start a graph over the `Sample` state."""
    return StateGraph(Sample)


def typed_graph() -> Builder:
    """Start a graph over the `Sample` state that declares `TypedInput` as its input."""
    return StateGraph(Sample, input_schema=TypedInput)


def record(name: str) -> Node:
    """Return a node that only records that it ran."""

    def node(state: Sample) -> Sample:
        return {"ran": [name]}

    return node


def chain(names: Sequence[str], special: dict[str, Node] | None = None) -> Builder:
    """Build a straight line through `names`; a node in `special` gets that body instead."""
    bodies = special or {}
    g = sample_graph()
    for name in names:
        g.add_node(name, bodies.get(name) or record(name))
    g.add_edge(START, names[0])
    for first, second in itertools.pairwise(names):
        g.add_edge(first, second)
    g.add_edge(names[-1], END)
    return g


def gate(state: Sample) -> Sample:
    """Pause for a decision and keep it. A reject never comes back: the platform ends the run."""
    decision = interrupt(APPROVAL_PAYLOAD, response_schema=Decision)
    return {"ran": ["gate"], "decision": decision}


def shaky(state: Sample) -> Sample:
    """Fail until attempt `succeed_on_attempt`, counting attempts in `attempts_file`.

    The count lives in a file because each attempt runs in a new child process. With no file
    named, every attempt fails.
    """
    path = state.get("attempts_file")
    if path is None:
        message = "shaky always fails when no attempts_file is given"
        raise RuntimeError(message)
    with Path(path).open("a") as file:
        file.write("attempt\n")
    attempt = len(Path(path).read_text().splitlines())
    if attempt < state.get("succeed_on_attempt", 1):
        message = f"shaky fails on attempt {attempt}"
        raise RuntimeError(message)
    return {"ran": ["shaky"]}


def wait(state: Sample) -> Sample:
    """Sleep for `wait_s` seconds, so a test has time to kill, cancel or time out the node."""
    time.sleep(state.get("wait_s", 0.0))
    return {"ran": ["wait"]}


def send(state: Sample) -> Sample:
    """Stand in for a side effect, then pass the `after_send` fault point."""
    run_context().fault_point("after_send")
    return {"ran": ["send"]}


def count(state: Sample) -> Sample:
    """Wait `wait_s` seconds, then report that it is half done, for a test to read off the run."""
    time.sleep(state.get("wait_s", 0.0))
    report_progress(1, 2, "half")
    return {"ran": ["count"]}


def not_json(state: Sample) -> Sample:
    """Leave a score that JSON cannot hold in the state.

    The NaN sits in a list because the checkpointer stores a bare number as JSON, which refuses
    it, while it stores a list in its binary format, which keeps it.
    """
    return {"ran": ["not_json"], "scores": [float("nan")]}


def spread(state: Sample) -> list[Send]:
    """Send each of the state's items to a run of piece of its own, all in one step."""
    return [Send("piece", {"items": [item]}) for item in state.get("items", [])]


def piece(state: Sample) -> Sample:
    """Record its one item. The item `bad` fails, a moment after its siblings have finished."""
    (item,) = state.get("items", [])
    if item == "bad":
        time.sleep(0.2)
        message = "piece fails on the item bad"
        raise RuntimeError(message)
    return {"ran": [f"piece {item}"]}


def fanned_graph() -> Builder:
    """Run a, then piece once for each item, in one step, then c."""
    g = sample_graph()
    g.add_node("a", record("a"))
    g.add_node("piece", piece)
    g.add_node("c", record("c"))
    g.add_edge(START, "a")
    g.add_conditional_edges("a", spread, ["piece"])
    g.add_edge("piece", "c")
    g.add_edge("c", END)
    return g


@task
def unit(name: str) -> str:
    """A unit of work inside a node, saved when it finishes."""
    return name


def work(state: Sample) -> Sample:
    """Do its work through a task, so the stream carries the task's own events too."""
    return {"ran": [unit("work").result()]}


def talk(state: Sample) -> Sample:
    """Log a line, so a test can see what the log context gives a node."""
    logger.info("inside_node")
    return {"ran": ["talk"]}


@workflow("linear", version=1)
def build_linear() -> object:
    """Run a, b and c on 1c0.5m."""
    return chain(["a", "b", "c"])


@workflow("typed", version=1)
def build_typed() -> object:
    """Run a; the graph declares its input, so a submit is checked against it."""
    g = typed_graph()
    g.add_node("a", record("a"))
    g.add_edge(START, "a")
    g.add_edge("a", END)
    return g


@workflow("two_pools", version=1)
def build_two_pools() -> object:
    """Run split on 1c0.5m, heavy on 2c2m and publish on 1c0.5m."""
    return chain(["split", "heavy", "publish"])


@workflow("limited", version=1)
def build_limited() -> object:
    """Run a, then slot, which has a node limit of 1, then c."""
    return chain(["a", "slot", "c"])


@workflow("limited", version=2)
def build_limited_2() -> object:
    """Version 2 has the same shape; only its settings raise the workflow limit."""
    return chain(["a", "slot", "c"])


@workflow("tenant_limited", version=1)
def build_tenant_limited() -> object:
    """Run a, then b; its settings limit the runs in progress per tenant."""
    return chain(["a", "b"])


@workflow("gated", version=1)
def build_gated() -> object:
    """Run a, then gate, which asks for approval, then c."""
    return chain(["a", "gate", "c"], {"gate": gate})


@workflow("flaky", version=1)
def build_flaky() -> object:
    """Run a, then shaky, which fails until a given attempt, then c."""
    return chain(["a", "shaky", "c"], {"shaky": shaky})


@workflow("slow", version=1)
def build_slow() -> object:
    """Run a, then wait, which sleeps for `wait_s` seconds, then c."""
    return chain(["a", "wait", "c"], {"wait": wait})


@workflow("fan", version=1)
def build_fan() -> object:
    """Run a, then x (on 1c0.5m) and y (on 2c2m) in one step, which breaks the step rule."""
    g = sample_graph()
    for name in ("a", "x", "y"):
        g.add_node(name, record(name))
    g.add_edge(START, "a")
    g.add_edge("a", "x")
    g.add_edge("a", "y")
    g.add_edge("x", END)
    g.add_edge("y", END)
    return g


@workflow("versioned", version=1)
def build_versioned_1() -> object:
    """Version 1: a, then b."""
    return chain(["a", "b"])


@workflow("versioned", version=2)
def build_versioned_2() -> object:
    """Version 2 adds c after b, so its shape differs from version 1."""
    return chain(["a", "b", "c"])


@workflow("faulty", version=1)
def build_faulty() -> object:
    """Run a, then send, which has the fault point `after_send`, then c."""
    return chain(["a", "send", "c"], {"send": send})


@workflow("progressing", version=1)
def build_progressing() -> object:
    """Run count, which reports its progress."""
    return chain(["count"], {"count": count})


@workflow("two_gates", version=1)
def build_two_gates() -> object:
    """Run a, then two gates in one step, which both pause."""
    g = sample_graph()
    g.add_node("a", record("a"))
    g.add_node("g1", gate)
    g.add_node("g2", gate)
    g.add_edge(START, "a")
    g.add_edge("a", "g1")
    g.add_edge("a", "g2")
    g.add_edge("g1", END)
    g.add_edge("g2", END)
    return g


@workflow("gated_twice", version=1)
def build_gated_twice() -> object:
    """Run a, then the gates g1 and g2 one after the other, then c."""
    return chain(["a", "g1", "g2", "c"], {"g1": gate, "g2": gate})


@workflow("fanned", version=1)
def build_fanned() -> object:
    """Run a, then piece once for each item with `Send`, then c, all on 1c0.5m."""
    return fanned_graph()


@workflow("fanned_pools", version=1)
def build_fanned_pools() -> object:
    """The fanned graph with piece on 2c2m, so the run stops before the fan-out."""
    return fanned_graph()


@workflow("unstorable", version=1)
def build_unstorable() -> object:
    """Run a, then not_json, which leaves a value in the state that JSON cannot hold."""
    return chain(["a", "not_json"], {"not_json": not_json})


@workflow("tasked", version=1)
def build_tasked() -> object:
    """Run work, which calls the task unit."""
    return chain(["work"], {"work": work})


@workflow("faulty_fan", version=1)
def build_faulty_fan() -> object:
    """Run a, then send and b in one step, so send's fault point fires on a pool thread."""
    g = sample_graph()
    g.add_node("a", record("a"))
    g.add_node("send", send)
    g.add_node("b", record("b"))
    g.add_edge(START, "a")
    g.add_edge("a", "send")
    g.add_edge("a", "b")
    g.add_edge("send", END)
    g.add_edge("b", END)
    return g


@workflow("chatty", version=1)
def build_chatty() -> object:
    """Run talk, which logs a line, then a."""
    return chain(["talk", "a"], {"talk": talk})
