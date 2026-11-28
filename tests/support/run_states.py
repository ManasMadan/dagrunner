"""Puts a run in the state a test needs by firing the run machine's events, as the platform does."""

import uuid
from collections.abc import Callable

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.types import JsonObject, TenantId, new_run_id
from modules.runs import (
    ApprovalRequest,
    Run,
    RunEvent,
    RunStep,
    RunUpdate,
    StateChange,
    StepOutcome,
    Transitioner,
)
from tests.support.builders import new_run
from tests.support.fakes import FakeClock

type Factory = Callable[[], PostgresUnitOfWork]

# What `ClaimRun` puts in a claim's detail; the metrics listener reads the queue wait from it.
CLAIM_DETAIL: JsonObject = {"worker_id": "w1", "queue_wait_s": 0.0}


def detail_for(event: RunEvent) -> JsonObject | None:
    """The detail the platform fires `event` with, where a listener depends on it."""
    return CLAIM_DETAIL if event is RunEvent.CLAIM else None


class RunStates:
    """Makes runs and walks them through the run machine on a real database."""

    def __init__(self, uow_factory: Factory, transitioner: Transitioner, clock: FakeClock) -> None:
        """Write through `uow_factory`, fire through `transitioner`, stamp times from `clock`."""
        self._uow_factory = uow_factory
        self._transitioner = transitioner
        self._clock = clock

    def queued(self, workflow: str = "linear", input: JsonObject | None = None) -> Run:
        """Insert a queued run of version 1 of `workflow` for tenant `a`."""
        new = new_run(workflow_name=workflow, tenant_id=TenantId("a"), input=input or {"ran": []})
        with self._uow_factory() as uow:
            run = uow.runs.insert(new, new_run_id(), self._clock.now())
            uow.commit()
        return run

    def fire(self, run: Run, event: RunEvent, update: RunUpdate | None = None) -> Run:
        """Fire `event` on `run` and commit; the event must go through."""
        with self._uow_factory() as uow:
            moved = self._transitioner.fire(uow, run, event, update, detail=detail_for(event))
            uow.commit()
        assert moved is not None
        return moved

    def dispatched(
        self, workflow: str = "linear", pool: str = "1c0.5m", nodes: tuple[str, ...] = ("a",)
    ) -> Run:
        """A run admitted to `pool` at `nodes` and dispatched now."""
        run = self.fire(
            self.queued(workflow), RunEvent.ADMIT, {"pool": pool, "segment_nodes": nodes}
        )
        return self.fire(run, RunEvent.DISPATCH, {"dispatched_at": self._clock.now()})

    def claimed(self, run: Run, worker_id: str = "w1") -> Run:
        """Claim a dispatched run for its next segment, the way `ClaimRun` does."""
        update: RunUpdate = {
            "segment": run.segment + 1,
            "worker_id": worker_id,
            "heartbeat_at": self._clock.now(),
        }
        return self.fire(run, RunEvent.CLAIM, update)

    def running(
        self, workflow: str = "linear", pool: str = "1c0.5m", nodes: tuple[str, ...] = ("a",)
    ) -> Run:
        """A run claimed for segment 1 by worker `w1`."""
        return self.claimed(self.dispatched(workflow, pool, nodes))

    def paused(self, payload: JsonObject | None = None) -> Run:
        """A `gated` run waiting for approval at its `gate` node since now."""
        request = ApprovalRequest("gate", payload or {"draft": "hello"}, self._clock.now(), "i-1")
        running = self.running("gated")
        return self.fire(running, RunEvent.PAUSE_FOR_APPROVAL, {"approval_request": request})

    def at_nodes(self, run: Run, nodes: tuple[str, ...]) -> Run:
        """Record `nodes` as running since now, as the segment runner does."""
        with self._uow_factory() as uow:
            update: RunUpdate = {"current_nodes": nodes, "step_started_at": self._clock.now()}
            assert uow.runs.update_owned(run.id, run.segment, update)
            uow.commit()
        return self.read(run)

    def record_step(self, run: Run, node: str) -> None:
        """Append a step saying `node` succeeded on its first try, as the segment runner does."""
        now = self._clock.now()
        step = RunStep(
            uuid.uuid7(), run.id, node, 1, StepOutcome.SUCCEEDED, None, "1c0.5m", "w1", now, now
        )
        with self._uow_factory() as uow:
            uow.steps.append(step)
            uow.commit()

    def read(self, run: Run) -> Run:
        """Read `run` back as it is now."""
        with self._uow_factory() as uow:
            stored = uow.runs.get(run.id)
        assert stored is not None
        return stored

    def history(self, run: Run) -> list[StateChange]:
        """The run's state history, oldest first."""
        with self._uow_factory() as uow:
            return list(uow.history.for_run(run.id))

    def events(self, run: Run) -> list[str]:
        """The names of the events fired on the run, oldest first."""
        return [change.event.value for change in self.history(run)]
