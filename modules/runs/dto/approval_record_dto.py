"""The record of an approve or reject event."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from core.types import JsonObject, RunId


@dataclass(frozen=True, slots=True)
class ApprovalRecord:
    """The record of an `approve` or `reject` event, with the request it answered.

    `response` is what the approver sent with an approve for the node to read; a reject keeps
    none, since no node reads it.
    """

    id: UUID
    run_id: RunId
    node: str
    payload: JsonObject
    decision: Literal["approve", "reject"]
    decided_by: str
    comment: str | None
    response: JsonObject | None
    requested_at: datetime
    decided_at: datetime
