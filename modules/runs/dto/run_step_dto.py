"""The record of one node having run once."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from core.errors import BaseError
from core.types import RunId
from modules.runs.enums.step_outcome import StepOutcome


# A step holding an error is unhashable (BaseError compares by its fields); nothing hashes them.
@dataclass(frozen=True, slots=True)
class RunStep:
    """The record of one node having run once. One is appended each time a node finishes.

    `worker_id` and `started_at` are None for a failure charged to a node that never reported
    a start, for example because the child process died before the node began: no worker
    recorded the node as running, so neither value is known.
    """

    id: UUID
    run_id: RunId
    node: str
    attempt: int
    outcome: StepOutcome
    error: BaseError | None
    pool: str
    worker_id: str | None
    started_at: datetime | None
    finished_at: datetime
