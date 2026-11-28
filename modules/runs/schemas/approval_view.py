"""One decided approval."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from core.types import JsonObject


class ApprovalView(BaseModel):
    """A gate that was decided: the request, the decision, who made it and when."""

    node: str
    payload: JsonObject
    decision: Literal["approve", "reject"]
    decided_by: str
    comment: str | None
    response: JsonObject | None
    requested_at: datetime
    decided_at: datetime
