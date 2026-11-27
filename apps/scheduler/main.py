"""The scheduler process: the five jobs of spec section 11 on one loop.

Usage: `python -m apps.scheduler.main`. It runs until SIGTERM, then closes the platform and
exits 0. The scheduler never loads workflow code: firing a schedule only inserts a row.
"""

import sys
import time
from collections.abc import Sequence
from pathlib import Path

from apps.platform import Platform, build_platform
from core.config.settings import get_settings
from core.logging import configure_logging, setup_logger
from core.process import HealthFile, ShutdownFlag, install_sigterm_handler
from modules.dispatch import BackupAdmitDispatchJob, RepublishJob
from modules.runs import DueRetriesJob
from modules.schedules import CronJob, Job, SchedulerLoop
from modules.workers import DeadWorkerJob

logger = setup_logger(__name__)


def build_jobs(platform: Platform) -> list[Job]:
    """Build the five jobs on the platform's operations."""
    return [
        BackupAdmitDispatchJob(platform.admit.execute, platform.dispatch.execute),
        DueRetriesJob(platform.retry_due.execute),
        DeadWorkerJob(platform.reap.execute),
        CronJob(platform.fire_schedules.execute),
        RepublishJob(platform.republish.execute),
    ]


def serve(jobs: Sequence[Job], health_file: Path | None) -> None:
    """Run the jobs until SIGTERM, touching the health file each time round."""
    shutdown = ShutdownFlag()
    install_sigterm_handler(shutdown)
    health = None if health_file is None else HealthFile(health_file)
    SchedulerLoop(jobs, time.sleep, shutdown, health).run_forever()


def main() -> int:
    """Run the scheduler until SIGTERM, then close the platform and exit 0."""
    settings = get_settings()
    configure_logging(settings.log_level)
    platform = build_platform(settings)
    logger.info("scheduler_started")
    try:
        serve(build_jobs(platform), settings.health_file)
    finally:
        platform.close()
    logger.info("scheduler_stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
