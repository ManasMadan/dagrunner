"""The admit operation: move queued runs to ready as their workflow's limits allow."""

from collections.abc import Callable, Sequence
from datetime import datetime

from core.logging import setup_logger
from core.types import RunId
from modules.dispatch.protocols.dispatch_unit_of_work_protocol import (
    DispatchUnitOfWork,
    DispatchUnitOfWorkFactory,
)
from modules.dispatch.services.limit_gate import LimitGate
from modules.runs import Run, RunEvent, RunState, RunUpdate, Transitioner, fired_under_lock
from modules.workflows import WorkflowSnapshot, pool_for_step

logger = setup_logger(__name__)

type Candidate = tuple[Run, WorkflowSnapshot | None]


class AdmitRuns:
    """Fires `admit` on queued runs, oldest first, while the workflow-level limits have room.

    A run blocked by its tenant's limit is passed over, so it does not hold back other tenants.
    Once a run is blocked by a limit on every tenant, the runs behind it that the same limit
    covers, at a value no higher, are passed over without a transaction: none of them can fit.
    A run pinned to a version with a higher limit is still checked (spec section 6, point 23).
    """

    def __init__(
        self,
        uow_factory: DispatchUnitOfWorkFactory,
        transitioner: Transitioner,
        gate: LimitGate,
        dispatch: Callable[..., object],
        batch: int = 100,
    ) -> None:
        """Keep the transaction source, the transitioner, the gate and the dispatch call.

        `batch` is how many queued runs one page reads.
        """
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._gate = gate
        self._dispatch = dispatch
        self._batch = batch

    def execute(self, workflow_name: str | None = None) -> int:
        """Admit the named workflow's queued runs, or every workflow's; return how many moved.

        Dispatch is asked for once every admission has committed.
        """
        if workflow_name is None:
            with self._uow_factory() as uow:
                names = list(uow.runs.workflows_with_queued())
        else:
            names = [workflow_name]
        moved = sum(self._admit(name) for name in names)
        self._dispatch()
        return moved

    def _admit(self, workflow_name: str) -> int:
        """Admit one workflow's queued runs, a page at a time; return how many moved.

        A page is read in a transaction of its own and each run is admitted in another, so no
        transaction holds the rows or the advisory locks of more than one run.
        """
        moved = 0
        full: dict[str, int] = {}
        after: tuple[datetime, RunId] | None = None
        while True:
            page = self._page(workflow_name, after)
            moved += sum(self._contained(run, snapshot, full) for run, snapshot in page)
            if len(page) < self._batch:
                return moved
            last, _ = page[-1]
            after = (last.created_at, last.id)

    def _page(self, workflow_name: str, after: tuple[datetime, RunId] | None) -> list[Candidate]:
        """Read one page of queued runs, each with the snapshot of the version it is pinned to."""
        with self._uow_factory() as uow:
            runs: Sequence[Run] = uow.runs.select_queued(workflow_name, self._batch, after)
            return [
                (run, uow.workflows.get(run.workflow_name, run.workflow_version)) for run in runs
            ]

    def _contained(self, run: Run, snapshot: WorkflowSnapshot | None, full: dict[str, int]) -> int:
        """Consider one run, logging and passing over one that raises.

        Runs go oldest first, so a run that raises on every pass would otherwise stop every
        run behind it from ever being admitted. Its transaction has already rolled back.
        """
        try:
            return self._consider(run, snapshot, full)
        except Exception:
            logger.exception("admit_run_failed", run_id=str(run.id))
            return 0

    def _consider(self, run: Run, snapshot: WorkflowSnapshot | None, full: dict[str, int]) -> int:
        """Admit one run if it fits; return 1 when it moved, else 0.

        `full` maps the key of each limit on every tenant found full in this pass to its value.
        """
        if snapshot is None:
            # Every run is created from a stored snapshot, so this is a broken row. I pass it
            # over rather than raise, so it cannot hold back the runs behind it.
            logger.error("run_has_no_snapshot", run_id=str(run.id), version=run.workflow_version)
            return 0
        if any(
            demand.key in full and demand.limit <= full[demand.key]
            for demand in self._gate.demands(run, snapshot)
        ):
            return 0
        with self._uow_factory() as uow:
            blocked = self._gate.blocked_by(uow, run, snapshot)
            if blocked is None:
                return self._admit_locked(uow, run, snapshot)
        if blocked.tenant_id is None:
            full[blocked.key] = blocked.limit
        return 0

    def _admit_locked(self, uow: DispatchUnitOfWork, run: Run, snapshot: WorkflowSnapshot) -> int:
        """Fire `admit` on the run as it is now, under its row lock; return 1 when it moved.

        The page's copy may be stale: the run can have been admitted, failed and replayed since,
        and be queued again at other nodes. The pool is decided from the nodes the run starts at,
        so I read it again rather than trust the copy. The run already knows those nodes: the
        entry nodes for a new run, the node it failed at for a replayed one.
        """
        fresh = uow.runs.get(run.id, for_update=True)
        if fresh is None or fresh.state is not RunState.QUEUED:
            return 0
        update: RunUpdate = {"pool": pool_for_step(snapshot, fresh.segment_nodes)}
        fired_under_lock(self._transitioner.fire(uow, fresh, RunEvent.ADMIT, update), run.id)
        uow.commit()
        return 1
