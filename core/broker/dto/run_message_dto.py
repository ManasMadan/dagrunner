"""The message that wakes a worker for one run."""

from dataclasses import dataclass

from core.types import RunId


@dataclass(frozen=True, slots=True)
class RunMessage:
    """Wakes a worker for one run. It carries the run ID only: Postgres holds everything else."""

    run_id: RunId
