"""The run: one run of a workflow, with every column of the `runs` table."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from core.errors import BaseError
from core.types import JsonObject, RunId, TenantId
from modules.runs.dto.approval_request_dto import ApprovalRequest
from modules.runs.dto.progress_dto import Progress
from modules.runs.dto.resume_dto import Resume
from modules.runs.enums.run_state import RunState
from modules.runs.enums.trigger import Trigger


# A run holding an error is unhashable (BaseError compares by its fields); nothing hashes runs.
@dataclass(frozen=True, slots=True)
class Run:
    """One run of a workflow, with every column of the `runs` table."""

    id: RunId
    workflow_name: str
    workflow_version: int
    tenant_id: TenantId
    state: RunState
    input: JsonObject
    result: JsonObject | None
    error: BaseError | None
    idempotency_key: str | None
    request_hash: str | None
    trigger: Trigger
    schedule_name: str | None
    schedule_fire_at: datetime | None
    pool: str | None
    segment_nodes: tuple[str, ...]
    segment: int
    worker_id: str | None
    heartbeat_at: datetime | None
    current_nodes: tuple[str, ...]
    step_started_at: datetime | None
    progress: Progress | None
    node_attempts: Mapping[str, int]
    segment_attempts: int
    retry_at: datetime | None
    approval_request: ApprovalRequest | None
    resume: Resume | None
    dispatched_at: datetime | None
    traceparent: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
