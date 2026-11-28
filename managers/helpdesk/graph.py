"""The helpdesk graph, registered as version 1."""

from collections.abc import Callable
from typing import Literal, Protocol

from langgraph.graph import END, START, StateGraph

from managers.helpdesk.nodes import acknowledge, answer, classify, draft, review, send
from managers.helpdesk.schemas import HelpdeskInput, HelpdeskState, HelpdeskUpdate
from modules.workflows import workflow


class HelpdeskNode(Protocol):
    """A node of this graph: a function of the state that returns the keys it writes."""

    def __call__(self, state: HelpdeskState) -> HelpdeskUpdate:
        """Run the node."""
        ...


class HelpdeskBuilder(Protocol):
    """The part of LangGraph's `StateGraph` this graph uses, with its loose types pinned."""

    def add_node(self, node: str, action: HelpdeskNode) -> object:
        """Add a named node."""
        ...

    def add_edge(self, start_key: str, end_key: str) -> object:
        """Add an edge."""
        ...

    def add_conditional_edges(
        self, source: str, path: Callable[[HelpdeskState], str], path_map: list[str]
    ) -> object:
        """Add an edge whose target `path` picks from `path_map`."""
        ...


def helpdesk_graph() -> HelpdeskBuilder:
    """Start a graph over `HelpdeskState` that takes a `HelpdeskInput`, typed as only what
    `build` uses."""
    return StateGraph(HelpdeskState, input_schema=HelpdeskInput)


def after_classify(state: HelpdeskState) -> Literal["answer", "acknowledge"]:
    """Route on what the LLM said: a product question is answered with no admin."""
    return "answer" if state["classification"]["category"] == "platform" else "acknowledge"


@workflow("helpdesk", version=1)
def build() -> object:
    """Classify; answer a product question, or acknowledge, draft and review anything else;
    then send."""
    g = helpdesk_graph()
    g.add_node("classify", classify)
    g.add_node("answer", answer)
    g.add_node("acknowledge", acknowledge)
    g.add_node("draft", draft)
    g.add_node("review", review)
    g.add_node("send", send)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", after_classify, ["answer", "acknowledge"])
    g.add_edge("answer", "send")
    g.add_edge("acknowledge", "draft")
    g.add_edge("draft", "review")
    g.add_edge("review", "send")
    g.add_edge("send", END)
    return g
