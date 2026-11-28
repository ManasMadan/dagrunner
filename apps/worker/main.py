"""Run a worker for `settings.pool` (spec section 12): `python -m apps.worker.main`.

It takes one run at a time off the pool's queue and runs each segment in a child process,
the only kind of process that loads workflow code. By default the child is forked from a
segment server this worker starts once (`apps.segment_server.main`), which has the heavy
modules imported already; `SEGMENT_LAUNCHER=subprocess` starts `python -m apps.segment.main`
fresh for each segment instead. SIGTERM hands the run it holds back and stops the loop.
"""

import os
import sys
import time
from functools import partial
from pathlib import Path

from apps.platform import build_platform
from core.broker import queue_for_pool
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_consumer import RabbitConsumer
from core.config.settings import Settings, get_settings
from core.logging import bind_context, configure_logging, setup_logger
from core.process import HealthFile, ShutdownFlag, StallWatchdog, install_sigterm_handler
from modules.telemetry.services.build_metrics import build_metrics
from modules.telemetry.services.log_processors import log_processors
from modules.telemetry.services.setup_telemetry import setup_telemetry
from modules.telemetry.services.timed_span import timed_span
from modules.workers import WorkerTimings
from modules.workers.protocols.child_launcher_protocol import ChildLauncher
from modules.workers.services.preloaded_launcher import PreloadedLauncher
from modules.workers.services.read_oom_kills import read_oom_kills
from modules.workers.services.run_worker import RunWorker
from modules.workers.services.subprocess_launcher import SubprocessLauncher

# The cgroup v2 file whose `oom_kill` counter rises when the kernel kills the child for memory.
MEMORY_EVENTS = Path("/sys/fs/cgroup/memory.events")
SEGMENT_COMMAND = (sys.executable, "-m", "apps.segment.main")
SEGMENT_SERVER_COMMAND = (sys.executable, "-m", "apps.segment_server.main")

logger = setup_logger(__name__)


def main() -> int:
    """Consume the pool's queue until SIGTERM, then close everything and exit 0."""
    shutdown = ShutdownFlag()
    install_sigterm_handler(shutdown)
    settings = get_settings()
    # Before the platform, so psycopg is instrumented before the first connection.
    exporting = setup_telemetry(
        "worker",
        settings.service_namespace,
        settings.otel_exporter_otlp_endpoint,
        settings.otel_export_timeout_s,
    )
    configure_logging(settings.log_level, log_processors(exporting=exporting))
    bind_context(worker_id=settings.worker_id, pool=settings.pool)
    platform = build_platform(settings)
    health = None if settings.health_file is None else HealthFile(settings.health_file)
    # The consumer and the producer each own a connection, so closing one never closes the other.
    consumer = RabbitConsumer(
        RabbitClient(settings.rabbitmq_url.get_secret_value()), queue_for_pool(settings.pool)
    )
    worker = RunWorker(
        consumer,
        platform.claim,
        platform.heartbeat,
        platform.complete,
        _launcher(settings),
        platform.clock,
        time.sleep,
        WorkerTimings(
            settings.heartbeat_interval_s, settings.heartbeat_timeout_s, settings.cancel_grace_s
        ),
        settings.worker_id,
        settings.pool,
        shutdown,
        lambda: read_oom_kills(MEMORY_EVENTS),
        health,
        partial(timed_span, build_metrics().segment_duration_s, {"pool": settings.pool}, "segment"),
    )
    # A loop stuck inside one call stops touching the health file; exiting lets Compose restart
    # the worker, which its health check alone would not.
    if health is not None:
        StallWatchdog(health, settings.stall_timeout_s, shutdown, os._exit).start()
    logger.info("worker_started")
    try:
        worker.run_forever()
    finally:
        platform.close()
    logger.info("worker_stopped")
    return 0


def _launcher(settings: Settings) -> ChildLauncher:
    """The launcher `SEGMENT_LAUNCHER` names; the preloaded one starts its server now.

    The server leaves when this process does: it reads the end of its request pipe.
    """
    if settings.segment_launcher == "subprocess":
        return SubprocessLauncher(SEGMENT_COMMAND, os.environ)
    return PreloadedLauncher(SEGMENT_SERVER_COMMAND, os.environ)


if __name__ == "__main__":
    sys.exit(main())
