"""The republish job: every 15 s it publishes again runs left without a message."""

from modules.dispatch.services.republish_job import RepublishJob


def test_the_republish_job_republishes_every_15_seconds() -> None:
    """Running the job calls `RepublishDispatched` once."""
    calls: list[str] = []
    job = RepublishJob(lambda: calls.append("republish"))
    job.run()
    assert (job.name, job.interval_s, calls) == ("republish", 15.0, ["republish"])
