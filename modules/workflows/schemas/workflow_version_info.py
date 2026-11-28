"""One registered version of a workflow, as the API shows it."""

from pydantic import BaseModel

from core.types import JsonObject
from modules.workflows.schemas.schedule_info import ScheduleInfo


class WorkflowVersionInfo(BaseModel):
    """A version's entry nodes, each node with the pool it runs on, its schedules, and the
    JSON Schema a run's input must fit (null when the version takes any JSON object)."""

    version: int
    description: str | None
    entry_nodes: list[str]
    nodes: dict[str, str]
    schedules: list[ScheduleInfo]
    input_schema: JsonObject | None
