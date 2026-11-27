"""Dispatching ready runs under the node limits and publishing them, on Postgres and RabbitMQ."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import quote

import pytest
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from apps.platform import Platform
from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.broker import RunMessage
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_consumer import RabbitConsumer
from core.types import JsonObject, RunId
from modules.dispatch import PoolRouter
from modules.dispatch.dispatch_module import build_dispatch_runs
from modules.runs import (
    RUN_MACHINE,
    Run,
    RunEvent,
    RunState,
    RunsUnitOfWork,
    RunUpdate,
    Transitioner,
)
from modules.runs.repositories.run_repository import PostgresRunRepository
from tests.support.meeting import Meeting
from tests.support.moves import fire, queue_run, read, ready_at
from tests.support.rabbit import RabbitManagement, vhost_of

pytestmark = pytest.mark.integration

SMALL = "runs.1c0.5m"
TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
RECEIVE_S = 5.0
LOG_LINE = TypeAdapter(dict[str, object])


class MeetingRuns(PostgresRunRepository):
    """The run repository with the first two ready selects held until both have read."""

    def __init__(self, session: Session, meeting: Meeting) -> None:
        """Use `session` and wait at `meeting` after each ready select."""
        super().__init__(session)
        self._meeting = meeting

    def select_ready(
        self, limit: int, after: tuple[datetime, RunId] | None = None
    ) -> Sequence[Run]:
        """Read the ready runs, then wait for the other dispatch to have read its own."""
        found = super().select_ready(limit, after)
        self._meeting.wait()
        return found


def test_dispatch_publishes_a_ready_run_to_its_pool(platform: Platform) -> None:
    """A ready run is dispatched at the clock's time and its ID reaches its pool's queue."""
    run = queue_run(platform, "linear", traceparent=TRACEPARENT)
    platform.admit.execute("linear")  # admit dispatches once it has committed
    dispatched = read(platform, run)
    assert (dispatched.state, dispatched.dispatched_at) == (
        RunState.DISPATCHED,
        platform.clock.now(),
    )
    assert platform.producer.depth(SMALL) == 1
    consumer = RabbitConsumer(
        RabbitClient(platform.settings.rabbitmq_url.get_secret_value()), SMALL
    )
    try:
        delivery = consumer.receive(RECEIVE_S)
    finally:
        consumer.close()
    assert delivery is not None
    assert (delivery.message, delivery.traceparent) == (RunMessage(run.id), TRACEPARENT)


def test_dispatch_holds_a_run_back_while_its_node_limit_is_full(platform: Platform) -> None:
    """`slot` admits one run at a time: B stays ready until A hands off to the next node."""
    first, second = queue_run(platform, "limited"), queue_run(platform, "limited")
    holder = ready_at(platform, first, "slot", "1c0.5m")
    assert platform.dispatch.execute() == 1
    waiting = ready_at(platform, second, "slot", "1c0.5m")
    assert platform.dispatch.execute() == 0
    assert read(platform, waiting).state == RunState.READY

    claimed = fire(platform, holder, RunEvent.CLAIM, {"segment": holder.segment + 1})
    fire(platform, claimed, RunEvent.HAND_OFF, {"pool": "1c0.5m", "segment_nodes": ("c",)})
    assert platform.dispatch.execute() == 2  # A on to `c`, and B into `slot`
    assert read(platform, waiting).state == RunState.DISPATCHED


def test_two_dispatches_at_once_do_not_pass_a_node_limit(platform: Platform) -> None:
    """Two dispatches holding different runs ready at `slot` (limit 1) take turns on its lock.

    Both have read their run before either counts, so without the lock both would see the slot
    free and both would dispatch.
    """
    runs = [ready_at(platform, queue_run(platform, "limited"), "slot", "1c0.5m") for _ in "ab"]
    meeting = Meeting()

    def meeting_uow() -> PostgresUnitOfWork:
        uow = platform.uow_factory()
        uow.runs = MeetingRuns(uow.session, meeting)
        return uow

    dispatch = build_dispatch_runs(
        meeting_uow, platform.transitioner, platform.producer, PoolRouter(), platform.clock, 1
    )
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(dispatch.execute) for _ in range(2)]
        moved = sorted(future.result(timeout=30) for future in futures)
    assert moved == [0, 1]
    assert sorted(read(platform, run).state for run in runs) == [
        RunState.DISPATCHED,
        RunState.READY,
    ]


class CancelFirst(Transitioner):
    """A transitioner that has the run cancelled elsewhere just before it fires anything."""

    def __init__(self, platform: Platform) -> None:
        """Fire through the platform's own transitioner, after the cancel."""
        super().__init__(RUN_MACHINE, [], platform.clock)
        self._platform = platform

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
        """Cancel the run in another transaction, then fire as asked."""
        fire(self._platform, run, RunEvent.CANCEL)
        return super().fire(uow, run, event, update, detail=detail, segment=segment)


def test_a_run_that_moved_after_it_was_read_is_not_published(platform: Platform) -> None:
    """A run cancelled between the page read and its dispatch is neither counted nor sent."""
    run = queue_run(platform, "linear")
    fire(platform, run, RunEvent.ADMIT, {"pool": "1c0.5m", "segment_nodes": ("a",)})
    dispatch = build_dispatch_runs(
        platform.uow_factory, CancelFirst(platform), platform.producer, PoolRouter(), platform.clock
    )
    assert dispatch.execute() == 0
    assert read(platform, run).state == RunState.CANCELLED
    assert platform.producer.depth(SMALL) == 0


def test_a_failed_publish_leaves_the_run_dispatched(
    platform: Platform, rabbit_management: RabbitManagement, capsys: pytest.CaptureFixture[str]
) -> None:
    """A publish the broker refuses is logged and the loop goes on to the next run.

    The refused run stays `dispatched` with no message; the republish job covers it.
    """
    vhost = quote(vhost_of(platform.settings.rabbitmq_url.get_secret_value()), safe="")
    rabbit_management.request("DELETE", f"/queues/{vhost}/runs.2c2m")
    heavy = ready_at(platform, queue_run(platform, "two_pools"), "heavy", "2c2m")
    light = queue_run(platform, "linear")
    platform.admit.execute("linear")  # its dispatch pass sends both, the older first
    assert [read(platform, run).state for run in (heavy, light)] == [
        RunState.DISPATCHED,
        RunState.DISPATCHED,
    ]
    assert platform.producer.depth(SMALL) == 1
    logged = [LOG_LINE.validate_json(line) for line in capsys.readouterr().out.splitlines()]
    assert [line["run_id"] for line in logged if line["event"] == "publish_failed"] == [
        str(heavy.id)
    ]


def test_a_ready_run_with_no_pool_is_left_ready(platform: Platform) -> None:
    """A ready run with nowhere to go is skipped and logged, and the runs behind it still go."""
    stray = fire(platform, queue_run(platform, "linear"), RunEvent.ADMIT)
    behind = queue_run(platform, "linear")
    platform.admit.execute("linear")
    assert [read(platform, run).state for run in (stray, behind)] == [
        RunState.READY,
        RunState.DISPATCHED,
    ]


def test_a_ready_run_whose_version_is_not_registered_is_left_ready(platform: Platform) -> None:
    """A ready run pinned to a version with no snapshot is skipped and logged."""
    stray = fire(
        platform,
        queue_run(platform, "wf"),
        RunEvent.ADMIT,
        {"pool": "1c0.5m", "segment_nodes": ("a",)},
    )
    assert platform.dispatch.execute() == 0
    assert read(platform, stray).state == RunState.READY
