"""What a caller supplies to create a run."""

from dataclasses import dataclass
from datetime import datetime

from core.types import JsonObject, TenantId
from modules.runs.enums.trigger import Trigger


@dataclass(frozen=True, slots=True)
class NewRun:
    """What a caller supplies to create a run. Everything else starts at its initial value."""

    workflow_name: str
    workflow_version: int
    tenant_id: TenantId
    input: JsonObject
    idempotency_key: str | None
    request_hash: str | None
    trigger: Trigger
    schedule_name: str | None
    schedule_fire_at: datetime | None
    traceparent: str | None
