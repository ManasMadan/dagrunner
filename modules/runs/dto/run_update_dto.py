"""The columns an event may set on a run alongside its state change."""

from collections.abc import Mapping
from datetime import datetime
from typing import TypedDict

from core.errors import BaseError
from core.types import JsonObject
from modules.runs.dto.approval_request_dto import ApprovalRequest
from modules.runs.dto.progress_dto import Progress
from modules.runs.dto.resume_dto import Resume


class RunUpdate(TypedDict, total=False):
    """The columns an event or an owned write may set alongside a state change.

    `state` is not here on purpose: only the run machine, through the transitioner, picks it.
    """

    pool: str | None
    segment_nodes: tuple[str, ...]
    segment: int
    worker_id: str | None
    heartbeat_at: datetime | None
    current_nodes: tuple[str, ...]
    step_started_at: datetime | None
    progress: Progress | None
    node_attempts: Mapping[str, int]
    segment_attempts: int
    retry_at: datetime | None
    approval_request: ApprovalRequest | None
    resume: Resume | None
    result: JsonObject | None
    error: BaseError | None
    dispatched_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
