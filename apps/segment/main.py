"""Run one segment of a run in this process, started by a worker (spec section 12).

Usage: `python -m apps.segment.main --run-id … --segment … --pool … --report-file …
--parent-pid …`, where the parent PID is the worker's own.
This is the one process that imports workflow code: it loads the managers by package name,
so nothing imports them statically. It exits 0 whether or not it wrote a report; a fault
point exits 70 and a lost parent 71, both without a report.
"""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from apps.postgres_unit_of_work import make_uow_factory
from core.clock import SystemClock
from core.config.settings import get_settings
from core.database.engine import create_engine_for
from core.logging import bind_context, configure_logging, setup_logger
from core.types import RunId
from modules.graph.services.checkpointer import open_checkpointer
from modules.retry import DefaultErrorClassifier
from modules.workers.services.parent_watch import watch_parent
from modules.workers.services.segment_report_file import write_report
from modules.workers.services.segment_runner import SegmentRunner
from modules.workflows import discover_workflows

logger = setup_logger(__name__)


class _Args(BaseModel):
    """The command line, parsed."""

    run_id: UUID
    segment: int
    pool: str
    report_file: Path
    parent_pid: int


def _parse(argv: Sequence[str] | None) -> _Args:
    """Read the command line."""
    parser = argparse.ArgumentParser(description="Run one segment of a run.")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--segment", required=True)
    parser.add_argument("--pool", required=True)
    parser.add_argument("--report-file", required=True)
    parser.add_argument("--parent-pid", required=True)
    return _Args.model_validate(vars(parser.parse_args(argv)))


def main(argv: Sequence[str] | None = None) -> int:
    """Run the segment and write its report, unless the run turned out to be another's."""
    args = _parse(argv)
    # First, before the slow imports of discovery, so a worker that dies early is noticed. The
    # watchdog and the fault points both end the process from threads other than the main
    # one, where only `os._exit` ends it.
    watch_parent(args.parent_pid, os._exit)
    settings = get_settings()
    configure_logging(settings.log_level)
    bind_context(run_id=str(args.run_id), segment=args.segment)
    for error in discover_workflows(settings.managers_package):
        logger.warning("manager_not_loaded", module=error.module, error=error.message)
    engine = create_engine_for(settings.database_url.get_secret_value())
    try:
        with open_checkpointer(settings.psycopg_url) as saver:
            runner = SegmentRunner(
                make_uow_factory(engine),
                saver,
                DefaultErrorClassifier(),
                SystemClock(),
                settings.fault_set,
                os._exit,
            )
            report = runner.run(RunId(args.run_id), args.segment, args.pool)
    finally:
        engine.dispose()
    if report is not None:
        write_report(args.report_file, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
