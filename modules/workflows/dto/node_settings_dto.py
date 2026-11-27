"""One node's resolved settings."""

from dataclasses import dataclass

from modules.retry import RetrySettings
from modules.workflows.dto.node_concurrency_dto import NodeConcurrency
from modules.workflows.dto.resources_dto import Resources


@dataclass(frozen=True, slots=True)
class NodeSettings:
    """One node's settings after the file's defaults and the platform's defaults are applied."""

    name: str
    runs_on: str
    resources: Resources | None
    retry: RetrySettings
    timeout_s: float
    concurrency: NodeConcurrency | None
