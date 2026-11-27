"""A whole workflow settings file, `workflows/<name>.yaml` (spec section 7)."""

from typing import Annotated

from pydantic import Field

from modules.workflows.schemas.defaults_file import DefaultsFile
from modules.workflows.schemas.node_file import NodeFile
from modules.workflows.schemas.run_concurrency_file import RunConcurrencyFile
from modules.workflows.schemas.schedule_file import ScheduleFile
from modules.workflows.schemas.strict_schema import Strict


class WorkflowFile(Strict):
    """A whole `workflows/<name>.yaml` file.

    Everything a file says is checked here, except what needs the graph, the pools or the
    other schedules to judge; `build_snapshot` checks those.
    """

    name: str
    version: Annotated[int, Field(strict=True, gt=0)]
    description: str | None = None
    schedules: tuple[ScheduleFile, ...] = ()
    concurrency: RunConcurrencyFile | None = None
    defaults: DefaultsFile | None = None
    nodes: dict[str, NodeFile] = Field(default_factory=dict)
