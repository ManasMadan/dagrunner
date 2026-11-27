"""Read the shape of a LangGraph graph, which is where a builder's result is recognised."""

from typing import TypeIs

from langgraph.graph import END, START, StateGraph

from modules.graph.protocols.compilable_protocol import Compilable
from modules.workflows import GraphShape, NotAGraph


def is_state_graph(value: object) -> TypeIs[Compilable]:
    """Tell whether `value` is an uncompiled `StateGraph`, typed as only what shape_of needs."""
    return isinstance(value, StateGraph)


def shape_of(graph: object) -> GraphShape:
    """Compile an uncompiled `StateGraph` without a checkpointer and read its nodes and edges.

    Entry nodes are the targets of edges from the start node. Raises `NotAGraph` for anything
    that is not a `StateGraph`, for one that does not compile, and for one with a conditional
    edge from the start node.
    """
    if not is_state_graph(graph):
        message = f"a workflow builder must return an uncompiled StateGraph, not {graph!r}"
        raise NotAGraph(message)
    try:
        drawn = graph.compile().get_graph()
    except ValueError as exc:
        message = f"the graph does not compile: {exc}"
        raise NotAGraph(message) from exc
    nodes = tuple(sorted(name for name in drawn.nodes if name not in (START, END)))
    edges = tuple(sorted((e.source, e.target, e.conditional) for e in drawn.edges))
    if any(source == START and conditional for source, _, conditional in edges):
        message = (
            "the graph routes before its first node; the platform must know a run's first "
            "step before it runs, so start with a plain node that does the routing"
        )
        raise NotAGraph(message)
    entry_nodes = tuple(sorted(target for source, target, _ in edges if source == START))
    return GraphShape(nodes=nodes, edges=edges, entry_nodes=entry_nodes)
