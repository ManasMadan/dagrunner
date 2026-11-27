"""The replay operation: send a failed run on from the node that failed."""

from collections.abc import Callable

from core.logging import setup_logger
from core.types import RunId
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.enums.run_event import RunEvent
from modules.runs.errors.run_not_found_error import RunNotFound
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWorkFactory
from modules.runs.services.fired_under_lock import fired_under_lock
from modules.runs.services.transitioner import Transitioner

logger = setup_logger(__name__)

# A replay starts the run's attempts afresh (spec section 6, point 8). The pool and the nodes
# the next segment starts at stay as they were, so the graph resumes at the failed node from
# its checkpoint (point 13).
REPLAY_CLEARS: RunUpdate = {"error": None, "finished_at": None, "node_attempts": {}}


class ReplayRun:
    """Fires `replay` on a failed run, making it ready again (spec section 11)."""

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        transitioner: Transitioner,
        dispatch: Callable[..., object],
    ) -> None:
        """Keep the collaborators and the dispatch call (`DispatchRuns`)."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._dispatch = dispatch

    def execute(self, run_id: RunId) -> Run:
        """Replay the run and return it as it now is.

        Raises `RunNotFound` for an unknown run and `InvalidTransition` for one that is not
        `failed`.
        """
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id, for_update=True)
            if run is None:
                raise RunNotFound(run_id)
            moved = self._transitioner.fire(uow, run, RunEvent.REPLAY, REPLAY_CLEARS)
            replayed = fired_under_lock(moved, run_id)
            uow.commit()
        # A lost dispatch is made good by the scheduler's backup job (spec section 15).
        try:
            self._dispatch()
        except Exception:
            logger.exception("dispatch_after_replay_failed", run_id=str(run_id))
        return replayed
