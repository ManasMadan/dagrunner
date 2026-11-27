"""The one place a run row is made."""

from collections.abc import Callable, Sequence
from dataclasses import replace

from core.clock import Clock
from core.types import new_run_id
from modules.runs.dto.new_run_dto import NewRun
from modules.runs.dto.run_dto import Run
from modules.runs.protocols.run_created_listener_protocol import RunCreatedListener
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWork


class RunCreator:
    """Inserts a `queued` run inside the caller's transaction and tells the listeners.

    `SubmitRun` and `FireSchedules` both create runs through it, each in its own transaction.
    """

    def __init__(
        self,
        clock: Clock,
        listeners: Sequence[RunCreatedListener] = (),
        new_traceparent: Callable[[], str | None] | None = None,
    ) -> None:
        """Keep the clock, the listeners, and where a run without a trace gets one."""
        self._clock = clock
        self._listeners = tuple(listeners)
        self._new_traceparent = new_traceparent

    def create(self, uow: RunsUnitOfWork, new: NewRun) -> Run:
        """Insert the run under a fresh ID and announce it.

        A run that arrives without a traceparent, such as a cron run, gets a new one when the
        creator was given a source of them, so every run has a trace of its own. Raises
        `DuplicateIdempotencyKey` or `DuplicateScheduleTick` and leaves the transaction usable.
        """
        if new.traceparent is None and self._new_traceparent is not None:
            new = replace(new, traceparent=self._new_traceparent())
        run = uow.runs.insert(new, new_run_id(), self._clock.now())
        for listener in self._listeners:
            listener.on_created(uow, run)
        return run
