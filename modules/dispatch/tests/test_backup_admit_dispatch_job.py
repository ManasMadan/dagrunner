"""The backup admit-and-dispatch job: every second it makes good a lost wake-up."""

from modules.dispatch.services.backup_admit_dispatch_job import BackupAdmitDispatchJob


def test_the_backup_job_admits_everything_then_dispatches_every_second() -> None:
    """Running the job admits every workflow's queued runs, then dispatches the ready ones."""
    calls: list[str] = []
    job = BackupAdmitDispatchJob(lambda: calls.append("admit"), lambda: calls.append("dispatch"))
    job.run()
    assert (job.name, job.interval_s, calls) == (
        "backup_admit_dispatch",
        1.0,
        ["admit", "dispatch"],
    )
