"""The immutable snapshot of one workflow version."""

from collections.abc import Mapping
from dataclasses import dataclass

from modules.workflows.dto.node_settings_dto import NodeSettings
from modules.workflows.dto.run_concurrency_dto import RunConcurrency
from modules.workflows.dto.schedule_entry_dto import ScheduleEntry


@dataclass(frozen=True, slots=True)
class WorkflowSnapshot:
    """Everything the platform knows about one version of a workflow without importing it."""

    name: str
    version: int
    description: str | None
    entry_nodes: tuple[str, ...]
    nodes: Mapping[str, NodeSettings]
    concurrency: RunConcurrency | None
    schedules: tuple[ScheduleEntry, ...]
    graph_hash: str
    content_hash: str
