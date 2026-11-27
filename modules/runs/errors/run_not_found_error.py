"""The error raised when no run has the ID asked for."""

from core.types import RunId
from modules.runs.errors.base_error import RunsError


class RunNotFound(RunsError):
    """No run has this ID."""

    type = "run_not_found"
    run_id: RunId

    def __init__(self, run_id: RunId) -> None:
        """Keep the ID and say it was not found."""
        self.run_id = run_id
        super().__init__(f"no run has the ID {run_id}")
