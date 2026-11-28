"""The shapes ticket_triage works with: its state, the LLM's classification and the delivery."""

from typing import Literal, NotRequired, TypedDict

from pydantic import BaseModel

type Category = Literal["billing", "technical", "account", "security", "other"]
type Severity = Literal["low", "medium", "high"]


class TicketDict(TypedDict):
    """A support ticket, as a run's input carries it."""

    subject: str
    description: str


class TriageInput(TypedDict):
    """What a run starts with: the ticket. It is the graph's `input_schema`, so the platform
    refuses any other shape at submit."""

    ticket: TicketDict


class ClassificationDict(TypedDict):
    """A classification as the state keeps it: plain JSON, so it can be stored and shown."""

    category: Category
    severity: Severity


class DeliveryDict(TypedDict):
    """What the external service answered for the reply it took."""

    delivery_id: str
    key: str
    received_at: str


class TriageState(TypedDict):
    """The graph's state. A node reads only what an earlier node has written.

    `approved_by` is there only when the ticket went through approval, and `delivery` only
    once send has run.
    """

    ticket: TicketDict
    classification: ClassificationDict
    draft: str
    approved_by: NotRequired[str]
    delivery: NotRequired[DeliveryDict]


class TriageUpdate(TypedDict, total=False):
    """What a node returns: the keys it writes."""

    ticket: TicketDict
    classification: ClassificationDict
    draft: str
    approved_by: str
    delivery: DeliveryDict


class Classification(BaseModel):
    """The structured answer the LLM is asked for."""

    category: Category
    severity: Severity


class DeliveryAnswer(BaseModel):
    """The external service's answer to a delivery, parsed where it enters."""

    delivery_id: str
    key: str
    received_at: str
