"""What `POST /runs` answers."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from modules.runs.enums.run_state import RunState


class RunAccepted(BaseModel):
    """The run a submit created, or the earlier run of a repeated idempotent request."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "run_id": "019a6b2e-7c1d-7f3a-9b2e-4c5d6e7f8a9b",
                    "state": "queued",
                    "workflow": "example_workflow",
                    "version": 1,
                    "tenant_id": "acme",
                    "created_at": "2026-11-27T09:00:00Z",
                }
            ]
        }
    )

    run_id: UUID
    state: RunState
    workflow: str
    version: int
    tenant_id: str
    created_at: datetime
