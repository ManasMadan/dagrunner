"""One schedule entry of a workflow version, as the API shows it."""

from pydantic import BaseModel

from core.types import JsonObject


class ScheduleInfo(BaseModel):
    """A cron entry: its name, cron line (UTC), the tenant it runs for and the input it sends."""

    name: str
    cron: str
    tenant_id: str
    input: JsonObject
