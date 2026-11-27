"""A live schedule entry."""

from dataclasses import dataclass
from datetime import datetime

from core.types import JsonObject, TenantId


@dataclass(frozen=True, slots=True)
class Schedule:
    """A live schedule entry, keyed by workflow name and schedule name across versions."""

    workflow_name: str
    name: str
    cron: str
    tenant_id: TenantId
    input: JsonObject
    next_fire_at: datetime
