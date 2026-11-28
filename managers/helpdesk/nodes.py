"""The helpdesk nodes, and the tasks that hold their LLM calls and deliveries.

Each LLM call and each delivery is a LangGraph task, so a re-run of a node gets a task's saved
result instead of doing the work again. A task's result is saved a moment after it returns, so a
crash in that moment can still repeat a delivery: each carries the run's stable idempotency key
for that node, and the helpdesk answers a repeat with its first delivery.
"""

from langchain_core.messages import HumanMessage
from langgraph.func import task
from pydantic import TypeAdapter, ValidationError

from core.types import JsonObject
from managers.helpdesk.errors import UnusableResponse
from managers.helpdesk.prompts import (
    ACKNOWLEDGE_INSTRUCTION,
    ANSWER_INSTRUCTION,
    CLASSIFY_INSTRUCTION,
    DRAFT_INSTRUCTION,
    classified_prompt,
    faq,
    ticket_text,
)
from managers.helpdesk.schemas import (
    Classification,
    ClassificationDict,
    DeliveryAnswer,
    DeliveryDict,
    HelpdeskState,
    HelpdeskUpdate,
    ReviewResponse,
    TicketDict,
)
from managers.helpdesk.settings import chat_model, http_client
from modules.graph.services.request_approval import request_approval
from modules.graph.services.run_context import run_context

# The run's input comes from outside the process, so classify checks it before anything else.
_TICKET = TypeAdapter(TicketDict)


def classification_json(classification: ClassificationDict) -> JsonObject:
    """Return a classification as the JSON object a payload carries."""
    return {"category": classification["category"], "severity": classification["severity"]}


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
    """Ask the LLM for a text about the classified ticket: the receipt or the draft."""
    prompt = classified_prompt(instruction, ticket, classification)
    return chat_model().invoke([HumanMessage(prompt)]).text


@task
def post_delivery(body: JsonObject) -> DeliveryDict:
    """Post a message to the helpdesk with the run's stable key for this node.

    The fault point comes after the helpdesk has answered and before this task's result is
    saved, which is the window where a crash makes the next attempt deliver again.
    """
    context = run_context()
    response = http_client().post(
        "/deliveries", json=body, headers={"Idempotency-Key": context.idempotency_key}
    )
    response.raise_for_status()
    answer = DeliveryAnswer.model_validate_json(response.content)
    context.fault_point("after_send")
    return {
        "delivery_id": answer.delivery_id,
        "key": answer.key,
        "received_at": answer.received_at,
        "duplicate": answer.duplicate,
    }


def classify(state: HelpdeskState) -> HelpdeskUpdate:
    """Check the ticket and have the LLM classify it."""
    ticket = _TICKET.validate_python(state["ticket"])
    return {"classification": ask_for_classification(ticket).result()}


def answer(state: HelpdeskState) -> HelpdeskUpdate:
    """Have the LLM answer a product question; it goes out with no admin."""
    return {"reply": ask_for_answer(state["ticket"]).result(), "resolution": "answered"}


def acknowledge(state: HelpdeskState) -> HelpdeskUpdate:
    """Have the LLM write a receipt and deliver it at once, before any admin looks."""
    ticket = state["ticket"]
    receipt = ask_for_text(ACKNOWLEDGE_INSTRUCTION, ticket, state["classification"]).result()
    body: JsonObject = {
        "ticket_id": ticket["id"],
        "kind": "acknowledgement",
        "body": receipt,
        "resolution": None,
        "decided_by": None,
    }
    return {"acknowledgement": post_delivery(body).result()}


def draft(state: HelpdeskState) -> HelpdeskUpdate:
    """Have the LLM draft a reply for an admin to review."""
    reply = ask_for_text(DRAFT_INSTRUCTION, state["ticket"], state["classification"]).result()
    run_context().fault_point("after_llm")
    return {"reply": reply}


def review(state: HelpdeskState) -> HelpdeskUpdate:
    """Pause until an admin approves, then take their edited reply and resolution.

    A reject ends the run at the platform and never comes back here. Raises `UnusableResponse`
    when the approval's response is not `{reply?, resolution?}`.
    """
    draft_text = state["reply"]
    decision = request_approval(
        {"draft": draft_text, "classification": classification_json(state["classification"])}
    )
    try:
        response = ReviewResponse.model_validate(decision["response"] or {})
    except ValidationError as error:
        raise UnusableResponse(str(error)) from error
    return {
        "approved_by": decision["decided_by"],
        "reply": draft_text if response.reply is None else response.reply,
        "resolution": response.resolution,
    }


def send(state: HelpdeskState) -> HelpdeskUpdate:
    """Deliver the final reply with its resolution and who approved it, if anyone did."""
    body: JsonObject = {
        "ticket_id": state["ticket"]["id"],
        "kind": "reply",
        "body": state["reply"],
        "resolution": state["resolution"],
        "decided_by": state.get("approved_by"),
    }
    return {"delivery": post_delivery(body).result()}
