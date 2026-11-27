"""Registers the sample workflows of `tests/support/managers/samples` with their settings files."""

from pathlib import Path

from core.clock import Clock, SystemClock
from modules.graph.services.shape_of import shape_of
from modules.retry import RetrySettings
from modules.workflows import (
    NodeDefaults,
    WorkflowsUnitOfWorkFactory,
    discover_workflows,
    load_pools,
)
from modules.workflows.workflows_module import build_register_workflows

WORKFLOWS = Path(__file__).parent / "workflows"
POOLS = load_pools(WORKFLOWS / "pools.yaml")
DEFAULTS = NodeDefaults(timeout_s=300.0, retry=RetrySettings(3, 1.0, 2.0, 60.0))


def sample_files() -> list[Path]:
    """Every sample settings file, without the pools file."""
    return sorted(path for path in WORKFLOWS.glob("*.yaml") if path.name != "pools.yaml")


def register_samples(uow_factory: WorkflowsUnitOfWorkFactory, clock: Clock | None = None) -> None:
    """Import the sample graphs and register every sample settings file against them.

    `clock` sets when the `versioned` schedules first fire; a test on a fake clock passes it.
    The broken sample manager fails to import on purpose; the samples this registers are not
    affected by it.
    """
    discover_workflows("tests.support.managers")
    register = build_register_workflows(
        uow_factory, POOLS, DEFAULTS, clock or SystemClock(), shape_of
    )
    register.execute(sample_files())
