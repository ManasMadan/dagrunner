from collections.abc import Callable
from typing import Protocol, TypedDict

import pytest
from langgraph.graph import END, START, StateGraph

from modules.graph.services.shape_of import shape_of
from modules.workflows import NotAGraph


class Triage(TypedDict, total=False):
    """The little state the shape tests need."""

    severity: str


class TriageInput(TypedDict):
    """An input type of its own, smaller than the state."""

    ticket: str


class Node(Protocol):
    """A graph node: a function of the state that returns an update."""

    def __call__(self, state: Triage) -> Triage:
        """Run the node."""
        ...


class Builder(Protocol):
    """The part of LangGraph's `StateGraph` these tests use, with its loose types pinned."""

    def add_node(self, node: str, action: Node) -> object:
        """Add a named node."""
        ...

    def add_edge(self, start_key: str, end_key: str) -> object:
        """Add an edge."""
        ...

    def add_conditional_edges(
        self, source: str, path: Callable[[Triage], str], path_map: list[str]
    ) -> object:
        """Add edges that a routing function picks between."""
        ...

    def compile(self) -> object:
        """Compile without a checkpointer."""
        ...


def triage_graph() -> Builder:
    """Start a graph over the `Triage` state."""
    return StateGraph(Triage)


def typed_graph() -> Builder:
    """Start a graph over the `Triage` state that declares `TriageInput` as its input."""
    return StateGraph(Triage, input_schema=TriageInput)


def keep(state: Triage) -> Triage:
    return {}


def mark(state: Triage) -> Triage:
    return {"severity": "low"}


def after_draft(state: Triage) -> str:
    return "approval" if state.get("severity") == "high" else "send"


def triage_like(draft: Node = keep, *, extra_edge: bool = False) -> Builder:
    """Build the graph of spec section 7, optionally with another node body or another edge."""
    g = triage_graph()
    g.add_node("classify", keep)
    g.add_node("draft", draft)
    g.add_node("approval", keep)
    g.add_node("send", keep)
    g.add_edge(START, "classify")
    g.add_edge("classify", "draft")
    g.add_conditional_edges("draft", after_draft, ["approval", "send"])
    g.add_edge("approval", "send")
    if extra_edge:
        g.add_edge("classify", "send")
    g.add_edge("send", END)
    return g


def test_shape_of_reads_nodes_edges_and_entry_nodes() -> None:
    shape = shape_of(triage_like())
    assert shape.nodes == ("approval", "classify", "draft", "send")
    assert shape.entry_nodes == ("classify",)
    assert ("draft", "approval", True) in shape.edges
    assert ("classify", "draft", False) in shape.edges
    assert list(shape.edges) == sorted(shape.edges)


def test_the_hash_changes_with_an_edge_and_not_with_a_node_body() -> None:
    first = shape_of(triage_like()).graph_hash
    assert shape_of(triage_like(draft=mark)).graph_hash == first
    assert shape_of(triage_like(extra_edge=True)).graph_hash != first


@pytest.mark.parametrize("thing", ["a graph", None, triage_like().compile()])
def test_shape_of_something_else_raises_not_a_graph(thing: object) -> None:
    with pytest.raises(NotAGraph, match="StateGraph"):
        shape_of(thing)


def test_a_graph_that_routes_before_its_first_node_raises_not_a_graph() -> None:
    g = triage_graph()
    g.add_node("draft", keep)
    g.add_node("send", keep)
    g.add_conditional_edges(START, after_draft, ["draft", "send"])
    g.add_edge("draft", END)
    g.add_edge("send", END)
    with pytest.raises(NotAGraph, match="first node"):
        shape_of(g)


def test_a_graph_that_does_not_compile_raises_not_a_graph() -> None:
    g = triage_graph()
    g.add_node("lonely", keep)
    with pytest.raises(NotAGraph, match="compile"):
        shape_of(g)


def test_a_graph_without_an_input_type_of_its_own_has_no_input_schema() -> None:
    """Its input would be the whole state, which tells a caller nothing, so none is kept."""
    assert shape_of(triage_like()).input_schema is None


def test_a_graph_with_an_input_type_has_its_json_schema() -> None:
    g = typed_graph()
    g.add_node("classify", keep)
    g.add_edge(START, "classify")
    g.add_edge("classify", END)
    assert shape_of(g).input_schema == {
        "description": "An input type of its own, smaller than the state.",
        "properties": {"ticket": {"title": "Ticket", "type": "string"}},
        "required": ["ticket"],
        "title": "TriageInput",
        "type": "object",
    }
