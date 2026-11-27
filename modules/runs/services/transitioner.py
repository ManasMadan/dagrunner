"""The one place a run's state changes."""

from collections.abc import Sequence

from core.clock import Clock
from core.statemachine import StateMachine
from core.types import JsonObject
from modules.runs.dto.run_dto import Run
from modules.runs.dto.run_update_dto import RunUpdate
from modules.runs.dto.state_change_dto import StateChange
from modules.runs.enums.run_event import RunEvent
from modules.runs.enums.run_state import RunState
from modules.runs.protocols.runs_unit_of_work_protocol import RunsUnitOfWork
from modules.runs.protocols.state_change_listener_protocol import StateChangeListener


class Transitioner:
    """Fires a named event on a run: the machine picks the target, one guarded update writes it.

    It is the only caller of the run repository's `transition`, so nothing else ever writes a
    run's state.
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
        return moved
