"""The classify, draft and send nodes, and the tasks that hold their LLM calls and the send.

Each LLM call and the send are LangGraph tasks, so a re-run of a node gets a task's saved
result instead of doing the work again. A task's result is saved a moment after it returns,
so a crash in that moment can still repeat it: the send carries a stable idempotency key for
exactly that case (spec section 15).
"""

from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import LLMResult
from langchain_core.runnables import Runnable, RunnableConfig, ensure_config
from langchain_core.runnables.config import merge_configs
from langgraph.func import task
from pydantic import BaseModel, TypeAdapter, ValidationError

from core.types import JsonObject
from managers.ticket_triage.errors import UnusableClassification
from managers.ticket_triage.schemas import (
    Classification,
    ClassificationDict,
    DeliveryAnswer,
    DeliveryDict,
    TicketDict,
    TriageState,
    TriageUpdate,
)
from managers.ticket_triage.settings import chat_model, http_client
from modules.graph.services.run_context import run_context

type StructuredModel = Runnable[LanguageModelInput, dict[str, object] | BaseModel]

# The run's input comes from outside the process, so classify checks it before anything else.
_TICKET = TypeAdapter(TicketDict)

CLASSIFY_INSTRUCTION = (
    "Classify this support ticket. The category is one of billing, technical, account, "
    "security or other. The severity is high for an outage, a security breach or data loss, "
    "and low otherwise."
)
REPLY_INSTRUCTION = "Write a short, friendly reply to this support ticket, which was classified as"


def ticket_text(ticket: TicketDict) -> str:
    """Write the ticket as the prompts end with it, after the `Ticket:` line."""
    return f"Ticket:\n{ticket['subject']}\n{ticket['description']}"


def classification_json(classification: ClassificationDict) -> JsonObject:
    """Return a classification as the JSON object a payload or a body carries."""
    return {"category": classification["category"], "severity": classification["severity"]}


def classify_ticket(model: BaseChatModel, ticket: TicketDict) -> ClassificationDict:
    """Ask `model` for a classification, and once more with the error if it does not fit.

    Text that is not JSON (`OutputParserException`) and JSON that does not fit, or no
    answer at all (`ValidationError`), both count as not fitting. Raises
    `UnusableClassification` when the second answer does not fit either.
    """
    replies = _Replies()
    # Added to the callbacks already in force, so the graph's own (streaming, tracing) still
    # see the call; a bound config would replace them.
    config = merge_configs(ensure_config(), {"callbacks": [replies]})
    structured = model.with_structured_output(Classification)
    messages: list[BaseMessage] = [
        HumanMessage(f"TASK: classify\n{CLASSIFY_INSTRUCTION}\n{ticket_text(ticket)}")
    ]
    try:
        return _ask(structured, messages, config)
    except (OutputParserException, ValidationError) as error:
        # The model sees its own answer before the error; an empty one has nothing to show.
        if replies.texts[-1]:
            messages.append(AIMessage(replies.texts[-1]))
        messages.append(HumanMessage(f"That answer did not fit: {error}\nPlease answer again."))
    try:
        return _ask(structured, messages, config)
    except (OutputParserException, ValidationError) as error:
        raise UnusableClassification(str(error)) from error


class _Replies(BaseCallbackHandler):
    """Keeps the text of each reply the model gives, so a bad one can be shown back to it.

    Structured output hands back only the parsed value or an error, never the reply itself,
    and a callback sees the reply whatever model or parser is in use.
    """

    def __init__(self) -> None:
        """Start with no replies seen."""
        super().__init__()
        self.texts: list[str] = []

    def on_llm_end(
        self,
        response: LLMResult,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: object,
    ) -> None:
        """Keep the text of every generation in the reply."""
        self.texts.extend(generation.text for batch in response.generations for generation in batch)


def _ask(
    structured: StructuredModel, messages: list[BaseMessage], config: RunnableConfig
) -> ClassificationDict:
    """Ask once and check the answer, whatever form the model gave it in."""
    answer: object = structured.invoke(messages, config)
    # The mock gives a Classification; a real model may give a dict, or None when it did not
    # use the schema. Validating covers all three.
    checked = Classification.model_validate(answer)
    return {"category": checked.category, "severity": checked.severity}


@task
def ask_for_classification(ticket: TicketDict) -> ClassificationDict:
    """Ask the LLM to classify the ticket."""
    return classify_ticket(chat_model(), ticket)


@task
def ask_for_reply(ticket: TicketDict, classification: ClassificationDict) -> str:
    """Ask the LLM for a reply to the ticket."""
    prompt = (
        f"TASK: reply\n{REPLY_INSTRUCTION} {classification['category']}, "
        f"{classification['severity']} severity.\n{ticket_text(ticket)}"
    )
    return chat_model().invoke([HumanMessage(prompt)]).text


@task
def post_delivery(body: JsonObject) -> DeliveryDict:
    """Post the reply to the external service with the run's stable key.

    The fault point comes after the service has answered and before this task's result is
    saved, which is the window where a crash makes the next attempt send again.
    """
    context = run_context()
    response = http_client().post(
        "/deliveries", json=body, headers={"Idempotency-Key": context.idempotency_key}
    )
    response.raise_for_status()
    answer = DeliveryAnswer.model_validate_json(response.content)
    context.fault_point("after_send")
    return {"delivery_id": answer.delivery_id, "key": answer.key, "received_at": answer.received_at}


def classify(state: TriageState) -> TriageUpdate:
    """Check the ticket and have the LLM classify it."""
    ticket = _TICKET.validate_python(state["ticket"])
    return {"classification": ask_for_classification(ticket).result()}


def draft(state: TriageState) -> TriageUpdate:
    """Have the LLM draft a reply."""
    reply = ask_for_reply(state["ticket"], state["classification"]).result()
    run_context().fault_point("after_llm")
    return {"draft": reply}


def send(state: TriageState) -> TriageUpdate:
    """Send the ticket, its classification and the reply to the external service."""
    ticket = state["ticket"]
    body: JsonObject = {
        "ticket": {"subject": ticket["subject"], "description": ticket["description"]},
        "classification": classification_json(state["classification"]),
        "reply": state["draft"],
    }
    return {"delivery": post_delivery(body).result()}
