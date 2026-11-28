"""The helpdesk graph, registered as version 1."""

from collections.abc import Callable
from typing import Literal, Protocol

from langgraph.graph import END, START, StateGraph

from managers.helpdesk.nodes import acknowledge, act, answer, classify, propose, review, use_tool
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


def after_propose(state: HelpdeskState) -> Literal["tool", "review"]:
    """A guarded tool call goes to the tool node, which asks the admin; anything else to the
    reply pause."""
    return "tool" if state["tool_call"] is not None else "review"


def after_review(state: HelpdeskState) -> Literal["act", "propose"]:
    """Carry out a decision; after a customer reply there is none, so propose again."""
    return "act" if state.get("decision") else "propose"


def after_act(state: HelpdeskState) -> Literal["propose", "__end__"]:
    """End once the admin closed the ticket; otherwise go round for the next turn."""
    return "__end__" if state["closed"] else "propose"


@workflow("helpdesk", version=1)
def build() -> object:
    """Classify; answer a product question, or acknowledge anything else; then loop turn by
    turn until the admin closes the ticket: propose either calls a guarded tool, which the tool
    node runs only on the admin's approval before proposing again, or drafts a reply that
    review pauses with and act sends."""
    g = helpdesk_graph()
    g.add_node("classify", classify)
    g.add_node("answer", answer)
    g.add_node("acknowledge", acknowledge)
    g.add_node("propose", propose)
    g.add_node("tool", use_tool)
    g.add_node("review", review)
    g.add_node("act", act)
    g.add_edge(START, "classify")
    g.add_conditional_edges("classify", after_classify, ["answer", "acknowledge"])
    g.add_edge("answer", "act")
    g.add_edge("acknowledge", "propose")
    g.add_conditional_edges("propose", after_propose, ["tool", "review"])
    g.add_edge("tool", "propose")
    g.add_conditional_edges("review", after_review, ["act", "propose"])
    g.add_conditional_edges("act", after_act, ["propose", END])
    return g
