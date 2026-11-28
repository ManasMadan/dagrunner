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


def approval(response: JsonObject) -> ApprovalDecision:
    """sam's approve with a response."""
    return {"decision": "approve", "decided_by": "sam", "comment": None, "response": response}


APPROVE_REFUND = approval({"type": "tool_decision", "approve": True})
SEND_AND_CLOSE = approval(
    {
        "type": "decision",
        "thread": [{"author": "customer", "body": "I was charged twice for November, $49."}],
        "reply": "Refunded.",
        "close": True,
    }
)


@pytest.mark.parametrize("again", ["continue", "resume"])
def test_a_crash_after_the_refund_leaves_one_refund_and_one_note(
    again: str, helpdesk: list[Delivery], external: ExternalService
) -> None:
    """The process dies after the refund reached the external service and before the task's
    result was saved. The tool node runs again, whether the platform continues the run or
    resumes it with the same decision (it keeps the decision until the next pause): it does
    not pause again, calls again with the same key and gets the first answer, so the customer
    gets one refund and one note, and the run goes on to the reply pause."""
    graph, config = compiled(build), thread()
    with segment_bound(binding()):
        graph.invoke(BILLING, config)
    crashing = binding(faults=frozenset({"helpdesk.tool:after_action@1"}))
    with segment_bound(crashing), pytest.raises(Crashed) as caught:
        graph.invoke(Command(resume=APPROVE_REFUND), config)
    assert caught.value.args == (FAULT_EXIT_CODE,)
    retry = None if again == "continue" else Command(resume=APPROVE_REFUND)
    with segment_bound(binding(node_attempts={"tool": 1})):
        final = STATE.validate_python(graph.invoke(retry, config))
    [refund] = external.deliveries()
    assert refund["key"] == f"{RUN}:tool:1:issue_refund:run"
    receipt, note = helpdesk
    assert (receipt.key, note.key) == (f"{RUN}:acknowledge", f"{RUN}:tool:1:issue_refund")
    assert note.body.action is not None
    assert note.body.action.reference == refund["delivery_id"]
    proposal = DELIVERY.validate_python(final["proposal"])
    assert (proposal["kind"], proposal["turn"]) == ("reply", 1)


def test_a_crash_after_the_reply_leaves_one_reply(
    helpdesk: list[Delivery], external: ExternalService
) -> None:
    """The process dies after the reply reached the helpdesk; the next attempt sends again
    with the same key and gets the first delivery back."""
    graph, config = compiled(build), thread()
    with segment_bound(binding()):
        graph.invoke(BILLING, config)
        graph.invoke(Command(resume=APPROVE_REFUND), config)
    crashing = binding(faults=frozenset({"helpdesk.act:after_send@1"}))
    with segment_bound(crashing), pytest.raises(Crashed):
        graph.invoke(Command(resume=SEND_AND_CLOSE), config)
    with segment_bound(binding(node_attempts={"act": 1})):
        final = STATE.validate_python(graph.invoke(None, config))
    assert len(external.deliveries()) == 1
    receipt, note, reply = helpdesk
    assert (receipt.key, note.key, reply.key) == (
        f"{RUN}:acknowledge",
        f"{RUN}:tool:1:issue_refund",
        f"{RUN}:act:2",
    )
    delivery = DELIVERY.validate_python(final["delivery"])
    assert (delivery["delivery_id"], delivery["duplicate"]) == (reply.delivery_id, True)
    assert final["closed"] is True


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
    """The text is the draft, the first good guarded call wins and close_ticket gives its
    reason."""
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
