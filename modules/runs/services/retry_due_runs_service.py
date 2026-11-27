"""The due-retries operation: make runs whose retry time has come ready again."""

from collections.abc import Callable

from core.clock import Clock
from core.logging import setup_logger
from modules.runs.enums.run_event import RunEvent
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWorkFactory
from modules.runs.services.transitioner import Transitioner

logger = setup_logger(__name__)


class RetryDueRuns:
    """Fires `retry_due` on each `retry_wait` run whose `retry_at` has passed, then dispatches."""

    def __init__(
        self,
        uow_factory: RunsUnitOfWorkFactory,
        transitioner: Transitioner,
        clock: Clock,
        dispatch: Callable[[], object],
        batch: int = 100,
    ) -> None:
        """Keep the transaction source, the transitioner, the clock and the dispatch call."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._clock = clock
        self._dispatch = dispatch
        self._batch = batch

    def execute(self) -> int:
        """Wake the due runs and return how many became `ready`."""
        with self._uow_factory() as uow:
            due = uow.runs.select_due_retries(self._clock.now(), self._batch)
            # The rows are locked and in `retry_wait`, so each event goes through.
            moved = sum(
                self._transitioner.fire(uow, run, RunEvent.RETRY_DUE, {"retry_at": None})
                is not None
                for run in due
            )
            uow.commit()
        if moved:
            # The runs are committed. A failed dispatch loses only a wake-up, which the
            # backup admit-and-dispatch job makes good, so it is logged and passed over.
            try:
                self._dispatch()
            except Exception:
                logger.exception("dispatch_after_retry_due_failed")
        return moved
