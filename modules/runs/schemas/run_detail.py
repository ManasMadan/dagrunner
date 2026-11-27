"""What `GET /runs/{run_id}` answers."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from core.types import JsonObject
from modules.runs.enums.run_action import RunAction
from modules.runs.enums.run_state import RunState
from modules.runs.enums.trigger import Trigger
from modules.runs.schemas.approval_request_view import ApprovalRequestView
from modules.runs.schemas.approval_view import ApprovalView
from modules.runs.schemas.error_view import ErrorView
from modules.runs.schemas.history_entry import HistoryEntry
from modules.runs.schemas.progress_view import ProgressView
from modules.runs.schemas.step_view import StepView


class RunDetail(BaseModel):
    """Everything about one run (spec 17): its state and what it allows, its records and times."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "run_id": "019a6b2e-7c1d-7f3a-9b2e-4c5d6e7f8a9b",
                    "workflow": "ticket_triage",
                    "version": 1,
                    "tenant_id": "acme",
                    "trigger": "api",
                    "state": "awaiting_approval",
                    "available_actions": ["approve", "cancel", "reject"],
                    "input": {"ticket": {"subject": "Outage", "description": "Site down"}},
                    "result": None,
                    "error": None,
                    "pool": "1c0.5m",
                    "segment": 1,
                    "worker_id": None,
                    "current_nodes": [],
                    "step_started_at": None,
                    "progress": None,
                    "node_attempts": {},
                    "retry_at": None,
                    "approval_request": {
                        "node": "approval",
                        "payload": {"draft": "We are on it."},
                        "requested_at": "2026-11-27T09:00:04Z",
                    },
                    "steps": [
                        {
                            "node": "classify",
                            "attempt": 1,
                            "outcome": "succeeded",
                            "error": None,
                            "pool": "1c0.5m",
                            "worker_id": "worker-1",
                            "started_at": "2026-11-27T09:00:01Z",
                            "finished_at": "2026-11-27T09:00:02Z",
                        }
                    ],
                    "approvals": [],
                    "history": [
                        {
                            "event": "admit",
                            "from_state": "queued",
                            "to_state": "ready",
                            "at": "2026-11-27T09:00:00Z",
                            "detail": {},
                        }
                    ],
                    "created_at": "2026-11-27T09:00:00Z",
                    "started_at": "2026-11-27T09:00:01Z",
                    "finished_at": None,
                }
            ]
        }
    )

    run_id: UUID
    workflow: str
    version: int
    tenant_id: str
    trigger: Trigger
    state: RunState
    available_actions: list[RunAction]
    input: JsonObject
    result: JsonObject | None
    error: ErrorView | None
    pool: str | None
    segment: int
    worker_id: str | None
    current_nodes: list[str]
    step_started_at: datetime | None
    progress: ProgressView | None
    node_attempts: dict[str, int]
    retry_at: datetime | None
    approval_request: ApprovalRequestView | None
    steps: list[StepView]
    approvals: list[ApprovalView]
    history: list[HistoryEntry]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
