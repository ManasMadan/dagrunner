"""The dead-worker job: every 5 s it fails the segments of workers that stopped heartbeating."""

from modules.workers.services.dead_worker_job import DeadWorkerJob


def test_the_dead_worker_job_reaps_every_5_seconds() -> None:
    """Running the job calls `ReapDeadWorkers` once."""
    calls: list[str] = []
    job = DeadWorkerJob(lambda: calls.append("reap"))
    job.run()
    assert (job.name, job.interval_s, calls) == ("dead_workers", 5.0, ["reap"])
