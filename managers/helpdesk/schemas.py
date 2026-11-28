"""The shapes helpdesk works with: its state, the LLM's classification, the admin's response and
the helpdesk's answer to a delivery."""

from typing import Literal, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict

type Category = Literal["platform", "billing", "technical", "account", "security", "other"]
type Severity = Literal["low", "medium", "high"]
type Resolution = Literal["answered", "open", "closed"]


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


class HelpdeskState(TypedDict):
    """The graph's state. A node reads only what an earlier node has written.

    `reply` is the answer or the draft, then the reply as the admin approved it.
    `acknowledgement` and `approved_by` are there only on the path through review.
    """

    ticket: TicketDict
    classification: ClassificationDict
    acknowledgement: NotRequired[DeliveryDict]
    approved_by: NotRequired[str]
    reply: str
    resolution: Resolution
    delivery: NotRequired[DeliveryDict]


class HelpdeskUpdate(TypedDict, total=False):
    """What a node returns: the keys it writes."""

    classification: ClassificationDict
    acknowledgement: DeliveryDict
    approved_by: str
    reply: str
    resolution: Resolution
    delivery: DeliveryDict


class Classification(BaseModel):
    """The structured answer the LLM is asked for."""

    category: Category
    severity: Severity


class ReviewResponse(BaseModel):
    """What the admin sends with an approve: the reply as edited, and whether the ticket closes.

    A missing reply means the draft as it is, and a missing resolution means closed.
    """

    model_config = ConfigDict(extra="forbid")

    reply: str | None = None
    resolution: Literal["closed", "open"] = "closed"


class DeliveryAnswer(BaseModel):
    """The helpdesk's answer to a delivery, parsed where it enters."""

    delivery_id: str
    key: str
    received_at: str
    duplicate: bool
