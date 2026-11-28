"""The one place a run's state changes."""

from collections.abc import Sequence

from core.clock import Clock
from core.logging import setup_logger
from core.statemachine import StateMachine
from core.types import JsonObject
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.dto.state_change_dto import StateChange
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWork
from modules.runs.protocols.state_change_listener_protocol import StateChangeListener

logger = setup_logger(__name__)


class Transitioner:
    """Fires a named event on a run: the machine picks the target, one guarded update writes it.

    It is the only caller of the run repository's `transition`, so nothing else ever writes a
    run's state, and the one place that logs every change. The line is written when the change
    is, inside the caller's transaction: a change that later rolls back has still been logged,
    and the state history is the record of what committed.
    """

    def __init__(
        self,
        machine: StateMachine[RunState, RunEvent],
        listeners: Sequence[StateChangeListener],
        clock: Clock,
    ) -> None:
        """Keep the machine, the listeners told of every change, and the clock."""
        self._machine = machine
        self._listeners = tuple(listeners)
        self._clock = clock

    def fire(
        self,
        uow: RunsUnitOfWork,
        run: Run,
        event: RunEvent,
        update: RunUpdate | None = None,
        *,
        detail: JsonObject | None = None,
        segment: int | None = None,
    ) -> Run | None:
        """Fire `event` on `run` as it was read, writing `update` with the new state.

        Raises `InvalidTransition` when the machine forbids the event in the run's state.
        Returns None when the guarded update changed no row: another writer moved the run
        first, or `segment` is no longer the run's. The listeners hear only of a change made.
        """
        target = self._machine.target(event, run.state)
        moved = uow.runs.transition(run.id, run.state, target, update or {}, segment)
        if moved is None:
            return None
        change = StateChange(run.id, event, run.state, target, self._clock.now(), detail or {})
        for listener in self._listeners:
            listener.on_change(uow, change)
        # Here rather than in a listener: a `StateChange` carries no workflow or tenant.
        logger.info(
            "run_state_changed",
            run_event=event.value,
            from_state=run.state.value,
            to_state=target.value,
            run_id=str(run.id),
            workflow=run.workflow_name,
            tenant_id=str(run.tenant_id),
        )
        return moved
