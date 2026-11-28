import pytest
from langchain_core.messages import AIMessage, ToolCall
from langgraph.types import Command
from pydantic import TypeAdapter

from core.types import JsonObject
from managers.helpdesk.graph import build
from managers.helpdesk.nodes import read_plan
from managers.helpdesk.tests.support import (
    BILLING,
    QUESTION,
    RUN,
    Crashed,
    Delivery,
    ExternalService,
    Prompts,
    binding,
    compiled,
    thread,
)
from modules.graph.dto.approval_decision_dto import ApprovalDecision
from modules.graph.services.run_context import FAULT_EXIT_CODE
from modules.graph.services.segment_bound import segment_bound

STATE = TypeAdapter(dict[str, object])
DELIVERY = TypeAdapter(dict[str, object])
APPROVE_REFUND: ApprovalDecision = {
    "decision": "approve",
    "decided_by": "sam",
    "comment": None,
    "response": {
        "type": "decision",
        "thread": [{"author": "customer", "body": "I was charged twice for November, $49."}],
        "reply": "Refunded.",
        "action": "approve",
        "close": True,
    },
}


@pytest.mark.parametrize("point", ["after_action", "after_send"])
def test_a_crash_in_act_leaves_one_refund_and_one_reply(
    point: str, helpdesk: list[Delivery], external: ExternalService
) -> None:
    """The process dies after the refund, or after the reply, reached its service and before
    the task's result was saved. The next attempt sends again with the same keys and gets the
    first answers back, so the customer gets one refund and one reply."""
    graph, config = compiled(build), thread()
    with segment_bound(binding()):
        graph.invoke(BILLING, config)
    crashing = binding(faults=frozenset({f"helpdesk.act:{point}@1"}))
    with segment_bound(crashing), pytest.raises(Crashed) as caught:
        graph.invoke(Command(resume=APPROVE_REFUND), config)
    assert caught.value.args == (FAULT_EXIT_CODE,)
    with segment_bound(binding(node_attempts={"act": 1})):
        final = STATE.validate_python(graph.invoke(None, config))
    [refund] = external.deliveries()
    assert refund["key"] == f"{RUN}:act:1:issue_refund"
    receipt, reply = helpdesk
    assert (receipt.key, reply.key) == (f"{RUN}:acknowledge", f"{RUN}:act:1")
    assert reply.body.action is not None
    assert reply.body.action.reference == refund["delivery_id"]
    delivery = DELIVERY.validate_python(final["delivery"])
    assert (delivery["delivery_id"], delivery["duplicate"]) == (
        reply.delivery_id,
        point == "after_send",
    )


def test_propose_asks_no_llm_while_waiting_on_the_customer(helpdesk: list[Delivery]) -> None:
    """After the auto-answer the assistant spoke last, so propose makes no LLM call: the only
    prompts are classify's and answer's."""
    prompts = Prompts()
    graph, config = compiled(build), thread(prompts)
    with segment_bound(binding()):
        graph.invoke(QUESTION, config)
    assert [line.split()[0] for line in prompts.first_lines] == ["Classify", "Answer"]
    assert len(helpdesk) == 1


def call(name: str, args: JsonObject) -> ToolCall:
    """One tool call as a model's answer carries it."""
    return {"name": name, "args": args, "id": name, "type": "tool_call"}


REFUND = call("issue_refund", {"reason": "twice", "amount_usd": 9.5})
RESET = call("reset_password", {"reason": "locked"})


def test_a_plan_reads_the_draft_the_first_action_and_the_close() -> None:
    """The text is the draft, the first good action wins and close_ticket gives its reason."""
    message = AIMessage(
        "Done.", tool_calls=[REFUND, RESET, call("close_ticket", {"reason": "solved"})]
    )
    assert read_plan(message, frozenset()) == {
        "draft": "Done.",
        "action": {
            "tool": "issue_refund",
            "label": "refund",
            "args": {"reason": "twice", "amount_usd": 9.5},
        },
        "close_reason": "solved",
    }


def test_unknown_bad_and_used_tool_calls_are_dropped() -> None:
    """A tool that does not exist, arguments that do not fit, and a tool already done or
    declined are each dropped; an empty text is no draft."""
    message = AIMessage(
        "",
        tool_calls=[
            call("delete_account", {"reason": "x"}),
            call("reset_password", {"reason": "x", "email": "a@b.c"}),
            call("close_ticket", {}),
            REFUND,
        ],
    )
    assert read_plan(message, frozenset({"issue_refund"})) == {
        "draft": None,
        "action": None,
        "close_reason": None,
    }
