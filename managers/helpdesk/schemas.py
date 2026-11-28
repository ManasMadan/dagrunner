"""The shapes helpdesk works with: its state, the proposal and decision of each turn, the LLM's
classification, the admin's response, and the answers to a delivery and an action."""

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field, with_config

from core.types import JsonObject

type Category = Literal["platform", "billing", "technical", "account", "security", "other"]
type Severity = Literal["low", "medium", "high"]


class TicketDict(TypedDict):
    """A support ticket as the helpdesk submits it."""

    id: str
    customer: str
    subject: str
    description: str


class HelpdeskInput(TypedDict):
    """What a run starts with: the ticket. It is the graph's `input_schema`, so the platform
    refuses any other shape at submit."""

    ticket: TicketDict


class ClassificationDict(TypedDict):
    """A classification as the state keeps it: plain JSON, so it can be stored and shown."""

    category: Category
    severity: Severity


class DeliveryDict(TypedDict):
    """What the helpdesk answered for a message it took."""

    delivery_id: str
    key: str
    received_at: str
    duplicate: bool


@with_config(ConfigDict(extra="forbid"))
class ThreadEntry(TypedDict):
    """One message of the ticket's thread, as the LLM reads it. Extra keys are refused where
    the helpdesk sends a thread back."""

    author: Literal["customer", "admin", "assistant"]
    body: str


class ActionDict(TypedDict):
    """An action the LLM suggests: the tool, its button noun and the arguments it gave."""

    tool: str
    label: str
    args: JsonObject


class Proposal(TypedDict):
    """What review pauses with: the next step the LLM proposes, for the admin to decide.

    `customer_messages` counts the customer entries of the thread it was made from, so the
    helpdesk can tell it is behind a reply that came in while the run was busy.
    """

    turn: int
    waiting_on: Literal["admin", "customer"]
    customer_messages: int
    classification: ClassificationDict
    draft: str | None
    action: ActionDict | None
    suggest_close: bool
    close_reason: str | None


class Plan(TypedDict):
    """The LLM's answer to the propose prompt, read into plain JSON."""

    draft: str | None
    action: ActionDict | None
    close_reason: str | None


class Decision(TypedDict):
    """What act carries out. `decided_by` is None for the assistant's own answer."""

    reply: str | None
    action: Literal["approve", "reject"] | None
    close: bool
    decided_by: str | None


class HelpdeskState(TypedDict):
    """The graph's state. A node reads only what an earlier node has written.

    `turn` counts the decisions taken so far. `proposal` is there from the first propose on,
    so the auto-answer's act runs without one. `decision` is None after a customer reply, which
    sends the run back to propose with nothing to carry out. `delivery` is the last one.
    """

    ticket: TicketDict
    classification: ClassificationDict
    turn: int
    thread: list[ThreadEntry]
    proposal: Proposal
    decision: NotRequired[Decision | None]
    actions_done: list[JsonObject]
    actions_declined: list[str]
    closed: bool
    acknowledgement: NotRequired[DeliveryDict]
    delivery: NotRequired[DeliveryDict]


class HelpdeskUpdate(TypedDict, total=False):
    """What a node returns: the keys it writes."""

    classification: ClassificationDict
    turn: int
    thread: list[ThreadEntry]
    proposal: Proposal
    decision: Decision | None
    actions_done: list[JsonObject]
    actions_declined: list[str]
    closed: bool
    acknowledgement: DeliveryDict
    delivery: DeliveryDict


class Classification(BaseModel):
    """The structured answer the LLM is asked for."""

    category: Category
    severity: Severity


class DecisionResponse(BaseModel):
    """The admin's decision, sent with an approve: the thread as the helpdesk has it, the reply
    (None sends no message), what to do with the suggested action, and whether to close."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["decision"]
    thread: list[ThreadEntry]
    reply: str | None
    action: Literal["approve", "reject"] | None
    close: bool


class CustomerRepliedResponse(BaseModel):
    """The helpdesk's approve when the customer wrote again: re-plan with the new thread."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["customer_replied"]
    thread: list[ThreadEntry]


type ReviewResponse = Annotated[
    DecisionResponse | CustomerRepliedResponse, Field(discriminator="type")
]


class DeliveryAnswer(BaseModel):
    """The helpdesk's answer to a delivery, parsed where it enters."""

    delivery_id: str
    key: str
    received_at: str
    duplicate: bool


class ExternalAnswer(BaseModel):
    """The external service's answer to an action, parsed where it enters; its ID is the
    action's reference."""

    delivery_id: str
