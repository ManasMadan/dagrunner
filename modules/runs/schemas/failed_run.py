"""One run on the failed-runs list."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from modules.runs.schemas.error_summary import ErrorSummary


class FailedRun(BaseModel):
    """A failed run: the node that failed, the attempt it failed on and its last error.

    `node` and `attempt` are None when the failure was charged to no node, for example a child
    process that died before its first node began.
    """

    run_id: UUID
    workflow: str
    version: int
    tenant_id: str
    node: str | None
    attempt: int | None
    error: ErrorSummary | None
    finished_at: datetime | None
