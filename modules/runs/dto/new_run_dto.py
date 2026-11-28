"""What a caller supplies to create a run."""

from dataclasses import dataclass
from datetime import datetime

from core.types import JsonObject, TenantId
from modules.runs.enums.trigger import Trigger


@dataclass(frozen=True, slots=True)
class NewRun:
    """What a caller supplies to create a run. Everything else starts at its initial value.

    `segment_nodes` is where the run's first segment starts: the entry nodes of the version it
    is pinned to. It is set here rather than at admission so that admission only ever decides
    whether a run fits, and a replayed run, which goes back through admission, keeps the nodes
    it failed at.
    """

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
    segment_nodes: tuple[str, ...]
