"""The cron operation: make one run for each schedule entry that is due (spec section 14)."""

from collections.abc import Callable

from core.clock import Clock
from core.logging import setup_logger
from modules.runs import DuplicateScheduleTick, NewRun, RunCreator, Trigger
from modules.schedules.protocols.schedules_unit_of_work_protocol import (
    SchedulesUnitOfWork,
    SchedulesUnitOfWorkFactory,
)
from modules.workflows import Schedule, next_fire_after

logger = setup_logger(__name__)


class FireSchedules:
    """Fires the due schedule entries in one transaction, then asks for their runs' admission.

    Exactly one run per tick is the unique index's job (workflow, entry, fire time); the row
    lock only saves a second scheduler the work. An entry whose last run is unfinished skips
    its tick, and every due entry moves to its first tick after now, so an outage gives one
    catch-up run, not one per missed tick.
    """

    def __init__(
        self,
        uow_factory: SchedulesUnitOfWorkFactory,
        creator: RunCreator,
        clock: Clock,
        admit: Callable[[str], object],
        batch: int = 100,
    ) -> None:
        """Keep the transaction source, the run creator, the clock and the admit call."""
        self._uow_factory = uow_factory
        self._creator = creator
        self._clock = clock
        self._admit = admit
        self._batch = batch

    def execute(self) -> int:
        """Fire every due entry and return how many runs were made."""
        made: list[str] = []
        with self._uow_factory() as uow:
            now = self._clock.now()
            for entry in uow.schedules.select_due(now, self._batch):
                if self._fire(uow, entry):
                    made.append(entry.workflow_name)
                uow.schedules.set_next_fire(
                    entry.workflow_name, entry.name, next_fire_after(entry.cron, now)
                )
            uow.commit()
        # The runs are committed. A failed admit loses only a wake-up, which the scheduler's
        # backup admit-and-dispatch job makes good, so it is logged and passed over.
        for workflow_name in dict.fromkeys(made):
            try:
                self._admit(workflow_name)
            except Exception:
                logger.exception("admit_after_fire_failed", workflow=workflow_name)
        return len(made)

    def _fire(self, uow: SchedulesUnitOfWork, entry: Schedule) -> bool:
        """Make the entry's run for this tick on the latest version; say whether one was made."""
        if uow.runs.has_unfinished_schedule_run(entry.workflow_name, entry.name):
            return False
        latest = uow.workflows.latest(entry.workflow_name)
        if latest is None:
            # Registration writes the snapshot before its schedules, so this is a damaged
            # table. One bad entry must not stop the others firing.
            logger.error(
                "schedule_without_workflow", workflow=entry.workflow_name, entry=entry.name
            )
            return False
        new = NewRun(
            workflow_name=latest.name,
            workflow_version=latest.version,
            tenant_id=entry.tenant_id,
            input=entry.input,
            idempotency_key=None,
            request_hash=None,
            trigger=Trigger.CRON,
            schedule_name=entry.name,
            schedule_fire_at=entry.next_fire_at,
            traceparent=None,
            segment_nodes=latest.entry_nodes,
        )
        try:
            self._creator.create(uow, new)
        except DuplicateScheduleTick:
            # Another scheduler made this tick's run first; the unique index decided.
            return False
        return True
