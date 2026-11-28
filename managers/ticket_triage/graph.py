"""The ticket_triage graph (spec section 7), registered as version 1."""

from collections.abc import Callable
from typing import Literal, Protocol

from langgraph.graph import END, START, StateGraph

from managers.ticket_triage.nodes import classification_json, classify, draft, send
from managers.ticket_triage.schemas import TriageInput, TriageState, TriageUpdate
from modules.graph.services.request_approval import request_approval
from modules.workflows import workflow


class TriageNode(Protocol):
    """A node of this graph: a function of the state that returns the keys it writes."""

    def __call__(self, state: TriageState) -> TriageUpdate:
        """Run the node."""
        ...


class TriageBuilder(Protocol):
    """The part of LangGraph's `StateGraph` this graph uses, with its loose types pinned."""

    def add_node(self, node: str, action: TriageNode) -> object:
        """Add a named node."""
        ...

    def add_edge(self, start_key: str, end_key: str) -> object:
        """Add an edge."""
        ...

    def add_conditional_edges(
        self, source: str, path: Callable[[TriageState], str], path_map: list[str]
    ) -> object:
        """Add an edge whose target `path` picks from `path_map`."""
        ...


def triage_graph() -> TriageBuilder:
    """Start a graph over `TriageState` that takes a `TriageInput`, typed as only what `build`
    uses."""
    return StateGraph(TriageState, input_schema=TriageInput)


def after_draft(state: TriageState) -> Literal["approval", "send"]:
    """Route on what the LLM said: only a high severity ticket waits for a human."""
    return "approval" if state["classification"]["severity"] == "high" else "send"


def approval(state: TriageState) -> TriageUpdate:
    """Pause the run until a human approves the draft; a reject ends the run instead."""
    decision = request_approval(
        {"draft": state["draft"], "classification": classification_json(state["classification"])}
    )
    return {"approved_by": decision["decided_by"]}


@workflow("ticket_triage", version=1)
def build() -> object:
    """Classify, draft, then approval for a high severity ticket, then send."""
    g = triage_graph()
    g.add_node("classify", classify)
    g.add_node("draft", draft)
    g.add_node("approval", approval)
    g.add_node("send", send)
    g.add_edge(START, "classify")
    g.add_edge("classify", "draft")
    g.add_conditional_edges("draft", after_draft, ["approval", "send"])
    g.add_edge("approval", "send")
    g.add_edge("send", END)
    return g
