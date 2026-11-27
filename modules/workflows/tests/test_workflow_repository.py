"""The workflow snapshots against a real Postgres."""

from datetime import UTC, datetime

import pytest

from modules.workflows.protocols import WorkflowsUnitOfWorkFactory
from tests.support.builders import snapshot

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def test_snapshots_round_trip_and_latest_is_the_highest_version(
    uow_factory: WorkflowsUnitOfWorkFactory,
) -> None:
    v1, v2 = snapshot(), snapshot(version=2, description=None, concurrency=None, schedules=())
    other = snapshot(name="other")
    with uow_factory() as uow:
        for snap in (v2, other, v1):
            uow.workflows.insert(snap, T0)
        uow.commit()
    with uow_factory() as uow:
        assert uow.workflows.get("wf", 1) == v1
        assert uow.workflows.get("wf", 3) is None
        assert uow.workflows.latest("wf") == v2
        assert uow.workflows.latest("missing") is None
        assert list(uow.workflows.all()) == [other, v1, v2]
