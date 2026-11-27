"""One registered version of a workflow, as the API shows it."""

from pydantic import BaseModel

from modules.workflows.schemas.schedule_info import ScheduleInfo


class WorkflowVersionInfo(BaseModel):
    """A version's entry nodes, each node with the pool it runs on, and its schedules."""

    version: int
    description: str | None
    entry_nodes: list[str]
    nodes: dict[str, str]
    schedules: list[ScheduleInfo]
