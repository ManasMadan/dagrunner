"""The metrics listener, wired into the transitioner and the run creator on a real Postgres."""

from collections.abc import Callable

import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.types import TenantId
from modules.runs import RunCreator, RunEvent, Trigger
from modules.runs.runs_module import build_transitioner
from modules.runs.services.claim_run_service import ClaimRun
from modules.telemetry import Metrics
from modules.telemetry.services.metrics_listener import MetricsListener
from tests.support.builders import new_run
from tests.support.fakes import FakeClock
from tests.support.run_states import RunStates
from tests.support.telemetry import attrs, sums

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]


def test_the_listener_counts_events_by_name_retries_and_queue_wait(
    uow_factory: Factory, clock: FakeClock, metrics: Metrics, reader: InMemoryMetricReader
) -> None:
    """Every event counts under its name and the state it led to; a claim records the queue wait."""
    transitioner = build_transitioner(clock, [MetricsListener(metrics)])
    runs = RunStates(uow_factory, transitioner, clock)
    run = runs.dispatched()
    clock.advance(4)
    claimed = ClaimRun(uow_factory, transitioner, clock).execute(run.id, "w1", "1c0.5m")
    assert claimed is not None
    runs.fire(claimed, RunEvent.SCHEDULE_RETRY)
    found = sums(reader)
    assert found["dagrunner.run.events"] == {
        attrs(event="admit", to_state="ready"): 1,
        attrs(event="dispatch", to_state="dispatched"): 1,
        attrs(event="claim", to_state="running"): 1,
        attrs(event="schedule_retry", to_state="retry_wait"): 1,
    }
    assert found["dagrunner.retries"] == {attrs(): 1}
    assert found["dagrunner.queue.wait"] == {attrs(): 4.0}


def test_a_created_run_counts_as_submitted_with_its_trigger(
    uow_factory: Factory, clock: FakeClock, metrics: Metrics, reader: InMemoryMetricReader
) -> None:
    """A run counts once when it is created, by workflow and by what created it."""
    creator = RunCreator(clock, [MetricsListener(metrics)])
    with uow_factory() as uow:
        creator.create(uow, new_run(workflow_name="linear", tenant_id=TenantId("a")))
        creator.create(
            uow,
            new_run(
                workflow_name="linear",
                trigger=Trigger.CRON,
                schedule_name="nightly",
                schedule_fire_at=clock.now(),
            ),
        )
        uow.commit()
    assert sums(reader)["dagrunner.runs.submitted"] == {
        attrs(workflow="linear", trigger="api"): 1,
        attrs(workflow="linear", trigger="cron"): 1,
    }
