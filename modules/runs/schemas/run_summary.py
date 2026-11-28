"""One run in a list, or as an action left it."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from pydantic.config import JsonDict

from modules.runs.enums.run_state import RunState

RUN_SUMMARY_EXAMPLE: JsonDict = {
    "run_id": "019a6b2e-7c1d-7f3a-9b2e-4c5d6e7f8a9b",
    "workflow": "example_workflow",
    "version": 1,
    "tenant_id": "acme",
    "state": "cancelled",
    "created_at": "2026-11-27T09:00:00Z",
    "finished_at": "2026-11-27T09:00:05Z",
}


class RunSummary(BaseModel):
    """A run's identity, state and times, without its records."""

    model_config = ConfigDict(json_schema_extra={"examples": [RUN_SUMMARY_EXAMPLE]})

    run_id: UUID
    workflow: str
    version: int
    tenant_id: str
    state: RunState
    created_at: datetime
    finished_at: datetime | None
