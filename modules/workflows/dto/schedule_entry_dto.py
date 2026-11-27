"""One entry of a workflow's schedules."""

from dataclasses import dataclass

from core.types import JsonObject, TenantId


@dataclass(frozen=True, slots=True)
class ScheduleEntry:
    """One entry of a workflow's `schedules` list."""

    name: str
    cron: str
    tenant_id: TenantId
    input: JsonObject
