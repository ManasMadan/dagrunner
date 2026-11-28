from dataclasses import asdict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START
from langgraph.types import Command

from modules.graph.dto.approval_decision_dto import ApprovalDecision
from modules.graph.errors import ApprovalPayloadNotJson, InvalidDecision
from modules.graph.services.request_approval import request_approval
from modules.graph.services.segment_bound import segment_bound
from modules.graph.tests.node_graphs import (
    Sketch,
    binding,
    gated,
    run_one_node,
    sketch_graph,
    thread,
)

APPROVE: ApprovalDecision = {
    "decision": "approve",
    "decided_by": "ann",
    "comment": None,
    "response": None,
}


def test_request_approval_pauses_and_returns_the_decision() -> None:
    """The node pauses with its payload, and a resume hands it the decision."""
    graph = gated().compile(checkpointer=InMemorySaver())
    config = thread()
    with segment_bound(binding()):
        graph.invoke({}, config)
        paused = graph.get_state(config)
        assert paused.next == ("gate",)
        pause = asdict(paused.interrupts[0])
        assert pause["value"] == {"draft": "hi"}
        graph.invoke(Command(resume=APPROVE), config)
    assert graph.get_state(config).values == {"ran": ["a", "c"], "approved_by": "ann"}


def test_request_approval_hands_the_node_the_response() -> None:
    """The human's response comes back in the decision, for the node to read."""
    seen: list[ApprovalDecision] = []

    def ask(state: Sketch) -> Sketch:
        seen.append(request_approval({"draft": "hi"}))
        return {}

    builder = sketch_graph()
    builder.add_node("gate", ask)
    builder.add_edge(START, "gate")
    builder.add_edge("gate", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    config = thread()
    approve: ApprovalDecision = {**APPROVE, "response": {"reply": "edited"}}
    with segment_bound(binding()):
        graph.invoke({}, config)
        graph.invoke(Command(resume=approve), config)
    assert seen == [approve]


def test_request_approval_refuses_a_resume_that_is_not_an_approval() -> None:
    """Only the platform resumes a pause, and only with an approval; anything else fails."""
    graph = gated().compile(checkpointer=InMemorySaver())
    config = thread()
    with segment_bound(binding()):
        graph.invoke({}, config)
        with pytest.raises(InvalidDecision):
            graph.invoke(Command(resume={"decision": "reject", "decided_by": "ann"}), config)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_request_approval_refuses_a_payload_that_is_not_a_json_object(bad: float) -> None:
    """A payload must store as JSON, which has no NaN or infinity."""
    with segment_bound(binding()), pytest.raises(ApprovalPayloadNotJson):
        run_one_node("gate", lambda: request_approval({"ratio": [bad]}))
