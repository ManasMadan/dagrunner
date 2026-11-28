"""Get the database and the broker ready for the other processes: `python -m apps.setup.main`.

Usage: `python -m apps.setup.main [--also PATH]…`. In order, it migrates our tables to head,
creates LangGraph's checkpoint tables, imports the managers and registers the settings files
directly inside the workflows folder (plus each `--also` file), and declares the queues of
every pool. Each step is safe to run again. It exits 0 when everything is ready and 1, with
the reason logged, when a manager does not import, a file cannot be registered or the broker
refuses the queues; any other failure ends it with a traceback and exit code 1, as Python does.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import BaseModel

from apps.postgres_unit_of_work import make_uow_factory
from core.broker.declare_topology import declare_topology
from core.broker.rabbit_client import RabbitClient
from core.clock import SystemClock
from core.config.settings import Settings, get_settings
from core.database.engine import create_engine_for
from core.errors import BaseError
from core.logging import configure_logging, setup_logger
from modules.graph.services.checkpointer import setup_checkpoint_tables
from modules.graph.services.shape_of import shape_of
from modules.retry import RetrySettings
from modules.workflows import NodeDefaults, discover_workflows, load_pools
from modules.workflows.workflows_module import build_register_workflows

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
POOLS_FILE = "pools.yaml"

logger = setup_logger(__name__)


class _Args(BaseModel):
    """The command line, parsed."""

    also: list[Path]


def migrate(database_url: str) -> None:
    """Upgrade our tables to the latest migration."""
    config = Config(ALEMBIC_INI)
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")


def workflow_files(settings: Settings, also: Sequence[Path]) -> list[Path]:
    """The settings files directly inside the workflows folder, without the pools file, then
    the extra ones. A sub-folder such as `next/` is loaded only through `--also`."""
    found = sorted(
        path for path in settings.workflows_dir.glob("*.yaml") if path.name != POOLS_FILE
    )
    return [*found, *also]


def node_defaults(settings: Settings) -> NodeDefaults:
    """The platform defaults a node gets where its file says nothing."""
    return NodeDefaults(
        timeout_s=settings.default_node_timeout_s,
        retry=RetrySettings(
            settings.default_retry_max_attempts,
            settings.default_retry_initial_delay_s,
            settings.default_retry_backoff_factor,
            settings.default_retry_max_delay_s,
        ),
    )


def register(settings: Settings, also: Sequence[Path]) -> list[str]:
    """Register every workflow file in one transaction and return the pool names."""
    pools = load_pools(settings.workflows_dir / POOLS_FILE)
    engine = create_engine_for(settings.database_url.get_secret_value())
    try:
        build_register_workflows(
            make_uow_factory(engine), pools, node_defaults(settings), SystemClock(), shape_of
        ).execute(workflow_files(settings, also))
    finally:
        engine.dispose()
    return sorted(pools)


def declare(settings: Settings, pools: Sequence[str]) -> None:
    """Declare the dead-letter queue and every pool's queue."""
    client = RabbitClient(settings.rabbitmq_url.get_secret_value())
    try:
        declare_topology(client, pools, settings.delivery_limit, settings.consumer_timeout_s)
    finally:
        client.close()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the four steps in order and return the exit code."""
    parser = argparse.ArgumentParser(description="Get the database and the broker ready.")
    parser.add_argument("--also", action="append", default=[])
    args = _Args.model_validate(vars(parser.parse_args(argv)))
    settings = get_settings()
    configure_logging(settings.log_level)
    migrate(settings.database_url.get_secret_value())
    setup_checkpoint_tables(settings.psycopg_url)
    errors = discover_workflows(settings.managers_package)
    for error in errors:
        logger.error("setup_failed", module=error.module, error=error.message)
    if errors:
        return 1
    try:
        pools = register(settings, args.also)
        declare(settings, pools)
    except BaseError as exc:
        logger.error("setup_failed", error=exc.message)
        return 1
    logger.info("setup_done", pools=pools)
    return 0


if __name__ == "__main__":
    sys.exit(main())
