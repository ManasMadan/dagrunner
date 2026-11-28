"""Read the shape of a LangGraph graph, which is where a builder's result is recognised."""

from typing import TypeIs

from langgraph.graph import END, START, StateGraph
from pydantic import TypeAdapter

from core.types import JsonObject
from modules.graph.protocols.compilable_protocol import Compilable
from modules.workflows import GraphShape, NotAGraph

_SCHEMA = TypeAdapter[JsonObject](JsonObject)


def is_state_graph(value: object) -> TypeIs[Compilable]:
    """Tell whether `value` is an uncompiled `StateGraph`, typed as only what shape_of needs."""
    return isinstance(value, StateGraph)


def shape_of(graph: object) -> GraphShape:
    """Compile an uncompiled `StateGraph` without a checkpointer and read its nodes, its edges
    and its input's JSON Schema.

    Entry nodes are the targets of edges from the start node. The input schema is read only
    when the graph was given an `input_schema` of its own; otherwise LangGraph would describe
    the whole state as the input, with every key a later node writes marked required.

    Raises `NotAGraph` for anything that is not a `StateGraph`, for one that does not compile,
    and for one with a conditional edge from the start node.
    """
    if not is_state_graph(graph):
        message = f"a workflow builder must return an uncompiled StateGraph, not {graph!r}"
        raise NotAGraph(message)
    try:
        compiled = graph.compile()
        drawn = compiled.get_graph()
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
    input_schema = (
        None
        if graph.input_schema is graph.state_schema
        else _SCHEMA.validate_python(compiled.get_input_jsonschema())
    )
    return GraphShape(nodes=nodes, edges=edges, entry_nodes=entry_nodes, input_schema=input_schema)
