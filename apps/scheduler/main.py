"""The scheduler process: the six jobs of spec section 11 on one loop.

Usage: `python -m apps.scheduler.main`. It runs until SIGTERM, then closes the platform and
exits 0. The scheduler never loads workflow code: firing a schedule only inserts a row.
"""

import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from apps.platform import Platform, build_platform
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_dead_letter_consumer import RabbitDeadLetterConsumer
from core.config.settings import get_settings
from core.logging import configure_logging, setup_logger
from core.process import HealthFile, ShutdownFlag, StallWatchdog, install_sigterm_handler
from modules.dispatch import BackupAdmitDispatchJob, DeadLetterJob, RepublishJob
from modules.runs import DueRetriesJob
from modules.schedules import CronJob, Job, SchedulerLoop
from modules.telemetry.services.build_metrics import build_metrics
from modules.telemetry.services.log_processors import log_processors
from modules.telemetry.services.setup_telemetry import setup_telemetry
from modules.workers import DeadWorkerJob

logger = setup_logger(__name__)


def build_jobs(platform: Platform) -> list[Job]:
    """Build the six jobs on the platform's operations.

    The dead-letter job opens a connection of its own, so its consumer never shares a channel
    with the producer.
    """
    rabbitmq_url = platform.settings.rabbitmq_url.get_secret_value()
    dead_lettered = build_metrics().dead_lettered
    # A zero first, so the series exists before the first dead letter and a rate sees that one.
    dead_lettered.add(0)
    return [
        BackupAdmitDispatchJob(platform.admit.execute, platform.dispatch.execute),
        DueRetriesJob(platform.retry_due.execute),
        DeadWorkerJob(platform.reap.execute),
        CronJob(platform.fire_schedules.execute),
        RepublishJob(platform.republish.execute),
        DeadLetterJob(
            lambda: RabbitDeadLetterConsumer(RabbitClient(rabbitmq_url)),
            platform.uow_factory,
            lambda: dead_lettered.add(1),
        ),
    ]


def serve(
    jobs: Sequence[Job],
    health_file: Path | None,
    stall_timeout_s: float,
    exit: Callable[[int], object] = os._exit,
) -> None:
    """Run the jobs until SIGTERM, touching the health file each time round.

    With a health file, a loop that stops touching it for `stall_timeout_s` ends the process
    through `exit`, so Compose restarts the one scheduler every timed transition depends on.
    """
    shutdown = ShutdownFlag()
    install_sigterm_handler(shutdown)
    health = None if health_file is None else HealthFile(health_file)
    if health is not None:
        StallWatchdog(health, stall_timeout_s, shutdown, exit).start()
    SchedulerLoop(jobs, time.sleep, shutdown, health).run_forever()


def main() -> int:
    """Run the scheduler until SIGTERM, then close the platform and exit 0."""
    settings = get_settings()
    # Before the platform, so psycopg is instrumented before the first connection.
    exporting = setup_telemetry(
        "scheduler",
        settings.service_namespace,
        settings.otel_exporter_otlp_endpoint,
        settings.otel_export_timeout_s,
    )
    configure_logging(settings.log_level, log_processors(exporting=exporting))
    platform = build_platform(settings)
    logger.info("scheduler_started")
    try:
        serve(build_jobs(platform), settings.health_file, settings.stall_timeout_s)
    finally:
        platform.close()
    logger.info("scheduler_stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
