"""The helpdesk nodes, and the tasks that hold their LLM calls and deliveries.

A guarded tool (a refund, a password reset) runs only in the `tool` node, through
`execute_guarded`, which asks the admin first; see `tools/guard.py`.

Each LLM call, action and delivery is a LangGraph task, so a re-run of a node gets a task's saved
result instead of doing the work again. A task's result is saved a moment after it returns, so a
crash in that moment can still repeat an action or a delivery: each carries a key that is the same
on every attempt of its turn, and the service it goes to answers a repeat with its first answer.
"""

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.func import task
from pydantic import TypeAdapter, ValidationError

from core.logging import setup_logger
from core.types import JsonObject
from managers.helpdesk.errors import NoDecision, NoToolCall, UnusableResponse
from managers.helpdesk.prompts import (
    ACKNOWLEDGE_INSTRUCTION,
    ANSWER_INSTRUCTION,
    CLASSIFY_INSTRUCTION,
    classified_prompt,
    faq,
    propose_prompt,
    ticket_text,
)
from managers.helpdesk.schemas import (
    ActionDict,
    Classification,
    ClassificationDict,
    CustomerRepliedResponse,
    Decision,
    DecisionResponse,
    DeclinedAction,
    DeliveryAnswer,
    DeliveryDict,
    DoneAction,
    HelpdeskState,
    HelpdeskUpdate,
    PauseContext,
    Plan,
    Proposal,
    ReviewResponse,
    ThreadEntry,
    TicketDict,
)
from managers.helpdesk.settings import chat_model, http_client
from managers.helpdesk.tools import TOOLS, tool_specs
from managers.helpdesk.tools.guard import execute_guarded
from modules.graph.services.request_approval import request_approval
from modules.graph.services.run_context import run_context

logger = setup_logger(__name__)

# The run's input comes from outside the process, so classify checks it before anything else.
_TICKET = TypeAdapter(TicketDict)
_RESPONSE = TypeAdapter[ReviewResponse](ReviewResponse)
_JSON_OBJECT = TypeAdapter[JsonObject](JsonObject)


@task
def ask_for_classification(ticket: TicketDict) -> ClassificationDict:
    """Ask the LLM to classify the ticket. An answer that does not fit raises, and the node's
    retry asks again."""
    structured = chat_model().with_structured_output(Classification)
    answer: object = structured.invoke(
        [HumanMessage(f"{CLASSIFY_INSTRUCTION}\n{ticket_text(ticket)}")]
    )
    checked = Classification.model_validate(answer)
    return {"category": checked.category, "severity": checked.severity}


@task
def ask_for_answer(ticket: TicketDict) -> str:
    """Ask the LLM to answer the question from the help articles."""
    prompt = f"{ANSWER_INSTRUCTION}\n\n{faq()}\n{ticket_text(ticket)}"
    return chat_model().invoke([HumanMessage(prompt)]).text


@task
def ask_for_text(instruction: str, ticket: TicketDict, classification: ClassificationDict) -> str:
    """Ask the LLM for a text about the classified ticket: the receipt."""
    prompt = classified_prompt(instruction, ticket, classification)
    return chat_model().invoke([HumanMessage(prompt)]).text


@task
def ask_for_plan(state: HelpdeskState) -> Plan:
    """Ask the LLM, with the tools bound, for the next reply and at most one tool call.

    It returns plain JSON, not the model's message, so the saved result is easy to store.
    """
    done = [f"{a['tool']} (reference {a['reference']})" for a in state["actions_done"]]
    declined = [action["tool"] for action in state["actions_declined"]]
    prompt = propose_prompt(
        state["ticket"], state["classification"], state["thread"], done, declined
    )
    message = chat_model().bind_tools(tool_specs()).invoke([HumanMessage(prompt)])
    used = {action["tool"] for action in state["actions_done"]}
    return read_plan(message, frozenset({*used, *declined}))


def read_plan(message: AIMessage, used: frozenset[str]) -> Plan:
    """Read the model's answer: its text is the draft, and its tool calls are checked.

    A call to a tool that does not exist, with arguments that do not fit, or to a tool in
    `used` (done or declined already) is dropped with a log line, so a tool the admin declined
    is never asked for again on this ticket. The first good guarded call (a refund or a reset)
    is the action and any more are dropped; a good `close_ticket` gives the reason to suggest
    closing.
    """
    action: ActionDict | None = None
    close_reason: str | None = None
    for call in message.tool_calls:
        tool = TOOLS.get(call["name"])
        if tool is None or tool.name in used:
            logger.warning("tool_call_dropped", tool=call["name"], why="unknown or used")
            continue
        try:
            args = tool.args.model_validate(call["args"])
        except ValidationError as error:
            logger.warning("tool_call_dropped", tool=tool.name, why=str(error))
            continue
        if not tool.guarded:
            close_reason = args.reason
        elif action is None:
            arguments = _JSON_OBJECT.validate_python(args.model_dump(mode="json"))
            action = {"tool": tool.name, "label": tool.label, "args": arguments}
        else:
            logger.warning("tool_call_dropped", tool=tool.name, why="one action per turn")
    return {"draft": message.text or None, "action": action, "close_reason": close_reason}


@task
def post_delivery(body: JsonObject, key: str) -> DeliveryDict:
    """Post a message to the helpdesk under `key`.

    The fault point comes after the helpdesk has answered and before this task's result is
    saved, which is the window where a crash makes the next attempt deliver again.
    """
    response = http_client().post("/deliveries", json=body, headers={"Idempotency-Key": key})
    response.raise_for_status()
    answer = DeliveryAnswer.model_validate_json(response.content)
    run_context().fault_point("after_send")
    return {
        "delivery_id": answer.delivery_id,
        "key": answer.key,
        "received_at": answer.received_at,
        "duplicate": answer.duplicate,
    }


def classify(state: HelpdeskState) -> HelpdeskUpdate:
    """Check the ticket, have the LLM classify it, and start the thread with its description."""
    ticket = _TICKET.validate_python(state["ticket"])
    return {
        "classification": ask_for_classification(ticket).result(),
        "thread": [{"author": "customer", "body": ticket["description"]}],
        "turn": 0,
        "tool_call": None,
        "actions_done": [],
        "actions_declined": [],
        "closed": False,
    }


def answer(state: HelpdeskState) -> HelpdeskUpdate:
    """Have the LLM answer a product question; act sends it with no admin."""
    reply = ask_for_answer(state["ticket"]).result()
    return {"decision": {"reply": reply, "close": False, "decided_by": None}}


def acknowledge(state: HelpdeskState) -> HelpdeskUpdate:
    """Have the LLM write a receipt and deliver it at once, before any admin looks.

    It does not join the thread, so the first proposal still answers the customer.
    """
    ticket = state["ticket"]
    receipt = ask_for_text(ACKNOWLEDGE_INSTRUCTION, ticket, state["classification"]).result()
    body: JsonObject = {
        "ticket_id": ticket["id"],
        "kind": "acknowledgement",
        "body": receipt,
        "resolution": None,
        "decided_by": None,
        "action": None,
    }
    key = run_context().idempotency_key
    return {"acknowledgement": post_delivery(body, key).result()}


def propose(state: HelpdeskState) -> HelpdeskUpdate:
    """Propose the next step when the customer spoke last: a guarded tool call, which goes to
    the tool node, or else the LLM's draft for the reply pause. When the customer did not speak
    last there is nothing to answer, so it makes no LLM call and the reply pause waits on the
    customer with no draft."""
    thread = state["thread"]
    proposal: Proposal = {
        "kind": "reply",
        "turn": state["turn"],
        "waiting_on": "customer",
        "customer_messages": _customer_messages(thread),
        "classification": state["classification"],
        "draft": None,
        "suggest_close": False,
        "close_reason": None,
        "actions_done": state["actions_done"],
        "actions_declined": state["actions_declined"],
    }
    if [entry["author"] for entry in thread[-1:]] == ["customer"]:
        plan = ask_for_plan(state).result()
        if plan["action"] is not None:
            # The draft that came with a tool call is dropped: the reply is drafted once the
            # admin has decided, so it can say what happened.
            return {"tool_call": plan["action"]}
        proposal = {
            **proposal,
            "waiting_on": "admin",
            "draft": plan["draft"],
            "suggest_close": plan["close_reason"] is not None,
            "close_reason": plan["close_reason"],
        }
    return {"tool_call": None, "proposal": proposal}


def use_tool(state: HelpdeskState) -> HelpdeskUpdate:
    """Run the guarded tool the LLM called, through the executor that asks the admin first.

    A done or declined tool is recorded and delivered as an action note, under a key that holds
    the turn and the tool; a customer reply instead takes the new thread and runs nothing.
    Either way the run goes back to propose, which drafts the reply knowing what happened.
    """
    call = state["tool_call"]
    if call is None:
        raise NoToolCall
    turn = state["turn"] + 1
    key = f"{run_context().idempotency_key}:{turn}:{call['tool']}"
    context: PauseContext = {
        "turn": state["turn"],
        "customer_messages": _customer_messages(state["thread"]),
        "classification": state["classification"],
    }
    tool = TOOLS[call["tool"]]
    outcome = execute_guarded(tool, call["args"], context, state["ticket"]["id"], key)
    update: HelpdeskUpdate = {"turn": turn, "tool_call": None}
    new_thread = outcome["thread"]
    if new_thread is not None:
        return {**update, "thread": new_thread}
    reference = outcome["reference"]
    done, declined = list(state["actions_done"]), list(state["actions_declined"])
    if reference is None:
        declined.append(DeclinedAction(tool=tool.name, label=tool.label))
    else:
        done.append(DoneAction(tool=tool.name, label=tool.label, reference=reference))
    body: JsonObject = {
        "ticket_id": state["ticket"]["id"],
        "kind": "action",
        "body": None,
        "resolution": None,
        "decided_by": outcome["decided_by"],
        "action": {
            "tool": tool.name,
            "label": tool.label,
            "outcome": outcome["outcome"],
            "reference": reference,
        },
    }
    return {
        **update,
        "delivery": post_delivery(body, key).result(),
        "actions_done": done,
        "actions_declined": declined,
    }


def _customer_messages(thread: list[ThreadEntry]) -> int:
    """Count the customer's entries in the thread."""
    return sum(entry["author"] == "customer" for entry in thread)


def review(state: HelpdeskState) -> HelpdeskUpdate:
    """Pause with the proposal until the helpdesk approves with a decision or a customer reply.

    No response (the local runner's approve) closes with no reply. A reject ends the run at
    the platform and never comes back here. Raises `UnusableResponse` for any other response.
    """
    proposal = state["proposal"]
    approval = request_approval(_JSON_OBJECT.validate_python(proposal))
    response = _read_response(approval["response"], state["thread"])
    update: HelpdeskUpdate = {"turn": state["turn"] + 1, "thread": response.thread}
    if isinstance(response, CustomerRepliedResponse):
        return {**update, "decision": None}
    decision: Decision = {
        "reply": response.reply,
        "close": response.close,
        "decided_by": approval["decided_by"],
    }
    return {**update, "decision": decision}


def _read_response(
    response: JsonObject | None, thread: list[ThreadEntry]
) -> DecisionResponse | CustomerRepliedResponse:
    """Parse the approval's response; None means close with no reply and the thread as it is."""
    if response is None:
        return DecisionResponse(type="decision", thread=thread, reply=None, close=True)
    try:
        return _RESPONSE.validate_python(response)
    except ValidationError as error:
        raise UnusableResponse(str(error)) from error


def act(state: HelpdeskState) -> HelpdeskUpdate:
    """Carry out the decision: make one delivery, even with no reply, so the ticket's status
    always moves through one. The key holds the turn, so no two turns share one."""
    decision = state.get("decision")
    if decision is None:
        raise NoDecision
    key = f"{run_context().idempotency_key}:{state['turn']}"
    reply, decided_by = decision["reply"], decision["decided_by"]
    body: JsonObject = {
        "ticket_id": state["ticket"]["id"],
        "kind": "reply",
        "body": reply,
        "resolution": _resolution(decided_by, close=decision["close"]),
        "decided_by": decided_by,
        "action": None,
    }
    thread = list(state["thread"])
    if reply is not None:
        thread.append({"author": "assistant" if decided_by is None else "admin", "body": reply})
    return {
        "delivery": post_delivery(body, key).result(),
        "thread": thread,
        "closed": decision["close"],
    }


def _resolution(decided_by: str | None, *, close: bool) -> str:
    """`answered` for the assistant's own answer, else `closed` or `open`."""
    if decided_by is None:
        return "answered"
    return "closed" if close else "open"
