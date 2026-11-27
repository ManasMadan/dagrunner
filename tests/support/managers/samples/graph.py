"""Small sample graphs that tests across the platform share. Their settings files are in
`tests/support/workflows`, and `tests/support/registration.py` registers them.

Every node appends its own name to `ran`, so a test reads which nodes ran, in order, from the
final state. Inputs start as `{"ran": []}` plus whatever a graph's knobs need.
"""

import itertools
import operator
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from modules.workflows import workflow

APPROVAL_PAYLOAD = {"question": "carry on?"}


class Decision(TypedDict, total=False):
    """What a paused gate is resumed with."""

    decision: str
    decided_by: str
    comment: str | None


class Sample(TypedDict, total=False):
    """The state of every sample graph."""

    ran: Annotated[list[str], operator.add]
    wait_s: float
    attempts_file: str
    succeed_on_attempt: int
    decision: Decision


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


def sample_graph() -> Builder:
    """Start a graph over the `Sample` state."""
    return StateGraph(Sample)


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


@workflow("linear", version=1)
def build_linear() -> object:
    """Run a, b and c on 1c0.5m."""
    return chain(["a", "b", "c"])


@workflow("two_pools", version=1)
def build_two_pools() -> object:
    """Run split on 1c0.5m, heavy on 2c2m and publish on 1c0.5m."""
    return chain(["split", "heavy", "publish"])


@workflow("limited", version=1)
def build_limited() -> object:
    """Run a, then slot, which has a node limit of 1, then c."""
    return chain(["a", "slot", "c"])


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
