"""One step a run has taken."""

from datetime import datetime

from pydantic import BaseModel

from modules.runs.enums.step_outcome import StepOutcome
from modules.runs.schemas.error_view import ErrorView


class StepView(BaseModel):
    """One node having run once: where, by whom, how it ended and when."""

    node: str
    attempt: int
    outcome: StepOutcome
    error: ErrorView | None
    pool: str
    worker_id: str | None
    started_at: datetime | None
    finished_at: datetime
