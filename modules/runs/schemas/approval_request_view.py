"""What a run is waiting for a human to approve."""

from datetime import datetime

from pydantic import BaseModel

from core.types import JsonObject


class ApprovalRequestView(BaseModel):
    """The node that asked, what it asked with, and when."""

    node: str
    payload: JsonObject
    requested_at: datetime
