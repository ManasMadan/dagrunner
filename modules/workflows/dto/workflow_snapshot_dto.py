"""The immutable snapshot of one workflow version."""

from collections.abc import Mapping
from dataclasses import dataclass

from core.types import JsonObject
from modules.workflows.dto.node_settings_dto import NodeSettings
from modules.workflows.dto.run_concurrency_dto import RunConcurrency
from modules.workflows.dto.schedule_entry_dto import ScheduleEntry


@dataclass(frozen=True, slots=True)
class WorkflowSnapshot:
    """Everything the platform knows about one version of a workflow without importing it.

    `input_schema` is the JSON Schema a run's input must fit, or None when the graph declares
    no input type of its own and any JSON object is taken.
    """

    name: str
    version: int
    description: str | None
    entry_nodes: tuple[str, ...]
    nodes: Mapping[str, NodeSettings]
    concurrency: RunConcurrency | None
    schedules: tuple[ScheduleEntry, ...]
    input_schema: JsonObject | None
    graph_hash: str
    content_hash: str
