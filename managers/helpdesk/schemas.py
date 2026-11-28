"""The shapes helpdesk works with: its state, the two pauses (a guarded tool call and a reply)
and the admin's responses to them, the LLM's classification, and the answers to a delivery and
an action."""

from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field, StrictBool, with_config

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
    """A guarded tool call the LLM made: the tool, its button noun and the arguments it gave."""

    tool: str
    label: str
    args: JsonObject


class DoneAction(TypedDict):
    """An action that ran: the tool, its noun and the external service's reference."""

    tool: str
    label: str
    reference: str


class DeclinedAction(TypedDict):
    """An action the admin refused: the tool and its noun."""

    tool: str
    label: str


class PauseContext(TypedDict):
    """What both pauses carry about the ticket: the turn, how many customer messages the step
    was made from, so the helpdesk can tell it is behind, and the classification."""

    turn: int
    customer_messages: int
    classification: ClassificationDict


class ToolRequest(TypedDict):
    """What the guarded executor pauses with: the tool the LLM called and its arguments."""

    kind: Literal["tool"]
    turn: int
    customer_messages: int
    classification: ClassificationDict
    tool: str
    label: str
    args: JsonObject


class ToolOutcome(TypedDict):
    """How a guarded tool call ended. `thread` is set only when the customer replied instead,
    in which case nothing ran; `reference` only when it ran."""

    outcome: Literal["done", "declined", "customer_replied"]
    decided_by: str
    reference: str | None
    thread: list[ThreadEntry] | None


class Proposal(TypedDict):
    """What review pauses with: the reply the LLM drafts, for the admin to edit and send.

    `customer_messages` counts the customer entries of the thread it was made from, so the
    helpdesk can tell it is behind a reply that came in while the run was busy.
    """

    kind: Literal["reply"]
    turn: int
    waiting_on: Literal["admin", "customer"]
    customer_messages: int
    classification: ClassificationDict
    draft: str | None
    suggest_close: bool
    close_reason: str | None
    actions_done: list[DoneAction]
    actions_declined: list[DeclinedAction]


class Plan(TypedDict):
    """The LLM's answer to the propose prompt, read into plain JSON."""

    draft: str | None
    action: ActionDict | None
    close_reason: str | None


class Decision(TypedDict):
    """What act carries out. `decided_by` is None for the assistant's own answer."""

    reply: str | None
    close: bool
    decided_by: str | None


class HelpdeskState(TypedDict):
    """The graph's state. A node reads only what an earlier node has written.

    `turn` counts the pauses resolved so far. `tool_call` is the guarded tool the last propose
    asked for, if any; the tool node clears it. `proposal` is there from the first reply pause
    on, so the auto-answer's act runs without one. `decision` is None after a customer reply,
    which sends the run back to propose with nothing to carry out. `delivery` is the last one.
    """

    ticket: TicketDict
    classification: ClassificationDict
    turn: int
    thread: list[ThreadEntry]
    tool_call: ActionDict | None
    proposal: Proposal
    decision: NotRequired[Decision | None]
    actions_done: list[DoneAction]
    actions_declined: list[DeclinedAction]
    closed: bool
    acknowledgement: NotRequired[DeliveryDict]
    delivery: NotRequired[DeliveryDict]


class HelpdeskUpdate(TypedDict, total=False):
    """What a node returns: the keys it writes."""

    classification: ClassificationDict
    turn: int
    thread: list[ThreadEntry]
    tool_call: ActionDict | None
    proposal: Proposal
    decision: Decision | None
    actions_done: list[DoneAction]
    actions_declined: list[DeclinedAction]
    closed: bool
    acknowledgement: DeliveryDict
    delivery: DeliveryDict


class Classification(BaseModel):
    """The structured answer the LLM is asked for."""

    category: Category
    severity: Severity


class DecisionResponse(BaseModel):
    """The admin's decision at the reply pause, sent with an approve: the thread as the
    helpdesk has it, the reply (None sends no message) and whether to close."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["decision"]
    thread: list[ThreadEntry]
    reply: str | None
    close: bool


class ToolDecisionResponse(BaseModel):
    """The admin's decision at a tool pause: only `approve: true` lets the tool run."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["tool_decision"]
    # Strict, so only JSON `true` runs a tool: "yes" or 1 is refused, not read as an approve.
    approve: StrictBool


class CustomerRepliedResponse(BaseModel):
    """The helpdesk's approve, at either pause, when the customer wrote again: re-plan with
    the new thread. At a tool pause the tool does not run."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["customer_replied"]
    thread: list[ThreadEntry]


type ReviewResponse = Annotated[
    DecisionResponse | CustomerRepliedResponse, Field(discriminator="type")
]
type ToolResponse = Annotated[
    ToolDecisionResponse | CustomerRepliedResponse, Field(discriminator="type")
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
