"""Register settings files against their graphs, and rewrite the live schedules."""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from core.clock import Clock
from core.logging import setup_logger
from modules.workflows.dto.graph_shape_dto import GraphShape
from modules.workflows.dto.node_defaults_dto import NodeDefaults
from modules.workflows.dto.pool_dto import Pool
from modules.workflows.dto.schedule_dto import Schedule
from modules.workflows.dto.workflow_snapshot_dto import WorkflowSnapshot
from modules.workflows.errors.registration_error import RegistrationError
from modules.workflows.errors.workflow_version_not_available_error import (
    WorkflowVersionNotAvailable,
)
from modules.workflows.protocols.workflows_unit_of_work_protocol import (
    WorkflowsUnitOfWork,
    WorkflowsUnitOfWorkFactory,
)
from modules.workflows.services.build_snapshot import build_snapshot
from modules.workflows.services.load_workflow_file import load_workflow_file
from modules.workflows.services.next_fire_after import next_fire_after
from modules.workflows.services.workflow_registry import Builder

logger = setup_logger(__name__)


class RegisterWorkflows:
    """Stores each file's snapshot once, refuses a change without a version bump, and makes the
    latest version's schedules the live ones.

    The registry and `shape_of` come in as callables, so this module never imports LangGraph.
    All files go in one transaction: a setup with one bad file stores nothing.
    """

    def __init__(
        self,
        uow_factory: WorkflowsUnitOfWorkFactory,
        pools: Mapping[str, Pool],
        defaults: NodeDefaults,
        clock: Clock,
        get_builder: Callable[[str, int], Builder],
        shape_of: Callable[[object], GraphShape],
    ) -> None:
        """Keep what a snapshot is built from and where it is stored."""
        self._uow_factory = uow_factory
        self._pools = pools
        self._defaults = defaults
        self._clock = clock
        self._get_builder = get_builder
        self._shape_of = shape_of

    def execute(self, files: Sequence[Path]) -> list[WorkflowSnapshot]:
        """Register every file and return their snapshots, in the order of the files.

        Raises `RegistrationError`: any code `build_snapshot` raises, `no_graph` when no graph is
        registered for a file's name and version, `not_a_graph` when its builder raises or
        returns something that is not a graph, and `changed_without_version_bump` when the
        stored snapshot of that version differs.
        """
        with self._uow_factory() as uow:
            registered = [self._register(uow, path) for path in files]
            snapshots = [snapshot for snapshot, _ in registered]
            # `all` is ordered by name and then version, so the last one seen is the latest.
            latest = {snapshot.name: snapshot for snapshot in uow.workflows.all()}
            for name in sorted({snapshot.name for snapshot in snapshots}):
                self._replace_schedules(uow, latest[name])
            uow.commit()
        for snapshot, changed in registered:
            logger.info(
                "workflow_registered",
                workflow=snapshot.name,
                version=snapshot.version,
                changed=changed,
            )
        return snapshots

    def _register(self, uow: WorkflowsUnitOfWork, path: Path) -> tuple[WorkflowSnapshot, bool]:
        """Build one file's snapshot and store it unless the same one is already there.

        Returns the snapshot and whether it was stored now (False when it already was).
        """
        file = load_workflow_file(path)
        try:
            builder = self._get_builder(file.name, file.version)
        except WorkflowVersionNotAvailable as exc:
            raise RegistrationError("no_graph", f"{path}: {exc.message}") from exc
        try:
            shape = self._shape_of(builder())
        # A builder is a manager's code, so it may raise anything; setup reports it as the
        # file's fault rather than crashing with a traceback.
        except Exception as exc:
            raise RegistrationError("not_a_graph", f"{path}: {exc!r}") from exc
        snapshot = build_snapshot(file, shape, self._pools, self._defaults)
        stored = uow.workflows.get(snapshot.name, snapshot.version)
        if stored is None:
            uow.workflows.insert(snapshot, self._clock.now())
            return snapshot, True
        if stored.content_hash != snapshot.content_hash:
            message = (
                f"{path}: workflow {snapshot.name!r} version {snapshot.version} is already "
                "registered with other settings or another graph; bump the version"
            )
            raise RegistrationError("changed_without_version_bump", message)
        return snapshot, False

    def _replace_schedules(self, uow: WorkflowsUnitOfWork, latest: WorkflowSnapshot) -> None:
        """Make the latest version's schedules the live ones (spec section 14).

        An entry keeps its `next_fire_at` while its cron text is unchanged, so a tick that is due
        is not lost to a deploy. An entry the latest version no longer has is removed.
        """
        name = latest.name
        live = {schedule.name: schedule for schedule in uow.schedules.for_workflow(name)}
        now = self._clock.now()
        for entry in latest.schedules:
            kept = live.pop(entry.name, None)
            next_fire_at = (
                kept.next_fire_at
                if kept is not None and kept.cron == entry.cron
                else next_fire_after(entry.cron, now)
            )
            uow.schedules.upsert(
                Schedule(name, entry.name, entry.cron, entry.tenant_id, entry.input, next_fire_at)
            )
        for gone in live:
            uow.schedules.delete(name, gone)
