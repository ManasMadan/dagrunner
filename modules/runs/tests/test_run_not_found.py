"""`RunNotFound` and the runs module's base error, checked on their own."""

import uuid

from core.types import RunId
from modules.runs import RunNotFound, RunsError


def test_run_not_found_names_the_run() -> None:
    """RunNotFound is a runs error that names the run."""
    run_id = RunId(uuid.UUID(int=7))
    error = RunNotFound(run_id)
    assert isinstance(error, RunsError)
    assert (error.type, error.run_id, error.message) == (
        "run_not_found",
        run_id,
        "no run has the ID 00000000-0000-0000-0000-000000000007",
    )
