"""The cancel operation: stop a run that has not finished."""

from collections.abc import Callable

from core.clock import Clock
from core.logging import setup_logger
from core.types import RunId
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState
from modules.runs.errors.run_not_found_error import RunNotFound
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWorkFactory
from modules.runs.services.fired_under_lock import fired_under_lock
from modules.runs.services.transitioner import Transitioner

logger = setup_logger(__name__)


class CancelRun:
    """Fires `request_cancel` on a running run and `cancel` on any other (spec section 11).

    A running run's child has to stop first, so it only moves to `cancelling` and the worker
    confirms. Every other unfinished run holds no worker and is cancelled at once. A finished
    run, or one already cancelling, is refused by the run machine.
    """

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        transitioner: Transitioner,
        clock: Clock,
        admit: Callable[..., object],
    ) -> None:
        """Keep the collaborators and the admit call (`AdmitRuns`)."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._clock = clock
        self._admit = admit

    def execute(self, run_id: RunId) -> Run:
        """Cancel the run, or ask its worker to, and return the run as it now is.

        Raises `RunNotFound` for an unknown run and `InvalidTransition` for a finished or
        cancelling one.
        """
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id, for_update=True)
            if run is None:
                raise RunNotFound(run_id)
            if run.state is RunState.RUNNING:
                event, update = RunEvent.REQUEST_CANCEL, RunUpdate()
            else:
                # A cancelled run keeps no gate that can no longer be decided.
                update = RunUpdate(finished_at=self._clock.now(), approval_request=None)
                event = RunEvent.CANCEL
            cancelled = fired_under_lock(self._transitioner.fire(uow, run, event, update), run_id)
            uow.commit()
        # The cancel may free a run slot. Admitting is cheap and idempotent, so I ask every time
        # rather than work out whether it did; a lost admission is made good by the scheduler's
        # backup job (spec section 15).
        try:
            self._admit(cancelled.workflow_name)
        except Exception:
            logger.exception("admit_after_cancel_failed", run_id=str(run_id))
        return cancelled
