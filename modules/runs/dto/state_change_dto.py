"""The record of one event fired on a run."""

from dataclasses import dataclass
from datetime import datetime

from core.types import JsonObject, RunId
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState


@dataclass(frozen=True, slots=True)
class StateChange:
    """One successful event, as the state-change listeners and the history see it."""

    run_id: RunId
    event: RunEvent
    from_state: RunState
    to_state: RunState
    at: datetime
    detail: JsonObject
