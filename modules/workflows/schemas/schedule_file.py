"""One entry of a settings file's `schedules`."""

from pydantic import Field

from core.types import JsonObject
from modules.workflows.schemas.strict_schema import Strict, TenantKey


class ScheduleFile(Strict):
    """One schedule entry. The cron expression is checked by `build_snapshot`."""

    name: str
    cron: str
    tenant_id: TenantKey
    input: JsonObject = Field(default_factory=dict)
