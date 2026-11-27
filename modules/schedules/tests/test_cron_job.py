"""The cron job: every 5 s it fires the due schedule entries."""

from modules.schedules.services.cron_job import CronJob


def test_the_cron_job_fires_the_schedules_every_5_seconds() -> None:
    """Running the job fires the schedules once."""
    calls: list[str] = []
    job = CronJob(lambda: calls.append("fire"))
    job.run()
    assert (job.name, job.interval_s, calls) == ("cron", 5.0, ["fire"])
