"""The review a paused run is waiting on, as dagrunner shows it."""

from pydantic import BaseModel

from core.types import JsonObject


class ApprovalRequestAnswer(BaseModel):
    """What the review node asked with: the draft and the classification."""

    payload: JsonObject
