"""The schedule entries against a real Postgres."""

import threading
from datetime import UTC, datetime, timedelta

import pytest

from core.types import TenantId
from modules.workflows import Schedule
from modules.workflows.protocols import WorkflowsUnitOfWorkFactory

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def entry(name: str, next_fire_at: datetime, workflow: str = "wf") -> Schedule:
    """A schedule entry for tenant `a`."""
    return Schedule(workflow, name, "*/5 * * * *", TenantId("a"), {"n": 1}, next_fire_at)


def test_schedules_upsert_delete_and_select_due(uow_factory: WorkflowsUnitOfWorkFactory) -> None:
    early, late = entry("early", T0), entry("late", T0 + timedelta(hours=1))
    with uow_factory() as uow:
        for schedule in (late, early, entry("elsewhere", T0, workflow="other")):
            uow.schedules.upsert(schedule)
        uow.commit()
    changed = Schedule("wf", "late", "0 * * * *", TenantId("b"), {"n": 2}, T0)
    with uow_factory() as uow:
        uow.schedules.upsert(changed)
        uow.schedules.delete("other", "elsewhere")
        uow.commit()
    with uow_factory() as uow:
        assert list(uow.schedules.for_workflow("wf")) == [early, changed]
        assert list(uow.schedules.for_workflow("other")) == []
        assert list(uow.schedules.select_due(T0, 1)) == [early]
        uow.schedules.set_next_fire("wf", "early", T0 + timedelta(minutes=5))
        uow.commit()
    with uow_factory() as uow:
        assert list(uow.schedules.select_due(T0, 10)) == [changed]


def test_select_due_skips_entries_another_transaction_holds(
    uow_factory: WorkflowsUnitOfWorkFactory,
) -> None:
    with uow_factory() as uow:
        uow.schedules.upsert(entry("one", T0))
        uow.schedules.upsert(entry("two", T0))
        uow.commit()
    with uow_factory() as first:
        assert [s.name for s in first.schedules.select_due(T0, 1)] == ["one"]
        seen: list[str] = []
        thread = threading.Thread(target=lambda: seen.extend(due_elsewhere(uow_factory)))
        thread.start()
        thread.join()
        assert seen == ["two"]


def due_elsewhere(uow_factory: WorkflowsUnitOfWorkFactory) -> list[str]:
    """Select due entries in a second transaction while the first still holds its rows."""
    with uow_factory() as uow:
        return [s.name for s in uow.schedules.select_due(T0, 10)]
