"""One event in a run's history."""

from datetime import datetime

from pydantic import BaseModel

from core.types import JsonObject
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState


class HistoryEntry(BaseModel):
    """An event fired on the run, the states it led from and to, and what it carried."""

    event: RunEvent
    from_state: RunState
    to_state: RunState
    at: datetime
    detail: JsonObject
