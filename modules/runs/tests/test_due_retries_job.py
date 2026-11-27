"""The due-retries job: every second it wakes the runs whose retry time has come."""

from modules.runs.services.due_retries_job import DueRetriesJob


def test_the_due_retries_job_wakes_due_runs_every_second() -> None:
    """Running the job calls `RetryDueRuns` once."""
    calls: list[str] = []
    job = DueRetriesJob(lambda: calls.append("retry_due"))
    job.run()
    assert (job.name, job.interval_s, calls) == ("due_retries", 1.0, ["retry_due"])
