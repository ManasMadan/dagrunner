"""What the helpdesk read of a ticket's run."""

from dataclasses import dataclass

from core.types import JsonObject


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    """The run's state, the payload its review asked with if it is waiting, and its full
    detail as `GET /runs/{id}` answered it, for the run panel."""

    state: str
    approval_payload: JsonObject | None
    detail: JsonObject
