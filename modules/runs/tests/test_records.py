"""The append-only records of a run: steps, approvals and state history."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from core.errors import BaseError
from core.types import new_run_id
from modules.runs import ApprovalRecord, RunEvent, RunState, RunStep, StateChange, StepOutcome
from modules.runs.protocols import RunsUnitOfWorkFactory
from tests.support.builders import new_run

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
T1 = T0 + timedelta(seconds=1)


def test_steps_approvals_and_history_append_and_read_back(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    with uow_factory() as uow:
        run = uow.runs.insert(new_run(), new_run_id(), T0)
        other = uow.runs.insert(new_run(), new_run_id(), T0)
        steps = [
            RunStep(
                uuid.uuid7(), run.id, "a", 1, StepOutcome.SUCCEEDED, None, "1c0.5m", "w", T0, T0
            ),
            RunStep(
                uuid.uuid7(),
                run.id,
                "b",
                1,
                StepOutcome.FAILED,
                BaseError("gone", type="worker_lost", node="b"),
                "1c0.5m",
                None,
                None,
                T1,
            ),
        ]
        approval = ApprovalRecord(
            uuid.uuid7(),
            run.id,
            "gate",
            {"amount": 3},
            "approve",
            "ana",
            None,
            {"ok": True},
            T0,
            T1,
        )
        changes = [
            StateChange(run.id, RunEvent.ADMIT, RunState.QUEUED, RunState.READY, T0, {}),
            StateChange(
                run.id, RunEvent.DISPATCH, RunState.READY, RunState.DISPATCHED, T1, {"pool": "x"}
            ),
        ]
        for step in steps:
            uow.steps.append(step)
        uow.approvals.append(approval)
        for change in changes:
            uow.history.append(change)
        uow.commit()
    with uow_factory() as uow:
        assert list(uow.steps.for_run(run.id)) == steps
        assert list(uow.approvals.for_run(run.id)) == [approval]
        assert list(uow.history.for_run(run.id)) == changes
        assert (
            list(uow.steps.for_run(other.id)),
            list(uow.approvals.for_run(other.id)),
            list(uow.history.for_run(other.id)),
        ) == ([], [], [])
