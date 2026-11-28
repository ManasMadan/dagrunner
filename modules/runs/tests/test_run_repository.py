"""The run repository against a real Postgres."""

import threading
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from sqlalchemy.exc import IntegrityError

from core.errors import BaseError
from core.types import TenantId, new_run_id
from modules.retry import PermanentError
from modules.runs import (
    ApprovalRequest,
    DuplicateIdempotencyKey,
    DuplicateScheduleTick,
    NewRun,
    Progress,
    Resume,
    Run,
    RunFilter,
    RunState,
    RunUpdate,
    Trigger,
)
from modules.runs.protocols import RunsUnitOfWorkFactory
from tests.support.builders import new_run

pytestmark = pytest.mark.integration

T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)


def insert(uow_factory: RunsUnitOfWorkFactory, new: NewRun | None = None, at: datetime = T0) -> Run:
    """Insert one queued run and commit."""
    with uow_factory() as uow:
        run = uow.runs.insert(new or new_run(), new_run_id(), at)
        uow.commit()
    return run


def move(
    uow_factory: RunsUnitOfWorkFactory,
    run: Run,
    to_state: RunState,
    update: RunUpdate | None = None,
    segment: int | None = None,
) -> Run | None:
    """Move a run from the state it is in to `to_state` and commit."""
    with uow_factory() as uow:
        moved = uow.runs.transition(run.id, run.state, to_state, update or {}, segment)
        uow.commit()
    return moved


def put(
    uow_factory: RunsUnitOfWorkFactory,
    state: RunState,
    new: NewRun | None = None,
    update: RunUpdate | None = None,
    at: datetime = T0,
) -> Run:
    """Insert a run and move it straight to `state`."""
    moved = move(uow_factory, insert(uow_factory, new, at), state, update)
    assert moved is not None
    return moved


def test_a_new_run_starts_queued_with_its_initial_values(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    run = insert(uow_factory, new_run(traceparent="00-abc-def-01", segment_nodes=("a",)))
    assert (run.state, run.segment, run.segment_nodes, run.node_attempts) == (
        RunState.QUEUED,
        0,
        ("a",),
        {},
    )
    assert (run.created_at, run.input, run.traceparent) == (T0, {"ticket": 1}, "00-abc-def-01")
    with uow_factory() as uow:
        assert uow.runs.get(run.id) == run
        assert uow.runs.get(new_run_id()) is None


def test_a_run_round_trips_with_its_json_columns_parsed(uow_factory: RunsUnitOfWorkFactory) -> None:
    error = PermanentError("bad input", node="send", traceback="tb")
    update: RunUpdate = {
        "pool": "2c2m",
        "segment_nodes": ("send",),
        "segment": 3,
        "worker_id": "w-1",
        "heartbeat_at": T0,
        "current_nodes": ("send", "log"),
        "step_started_at": T0,
        "progress": Progress("send", 3, 10, "chunk 3", T0),
        "node_attempts": {"send": 2},
        "retry_at": T0 + timedelta(seconds=4),
        "approval_request": ApprovalRequest("gate", {"amount": 12.5, "tags": ["x"]}, T0, "i-1"),
        "resume": Resume("i-1", {"decision": "approve"}),
        "segment_attempts": 1,
        "result": {"ok": True, "nested": {"n": None}},
        "error": error,
        "dispatched_at": T0,
        "started_at": T0,
        "finished_at": T0,
    }
    run = put(uow_factory, RunState.RUNNING, update=update)
    with uow_factory() as uow:
        stored = uow.runs.get(run.id, for_update=True)
    assert stored == run
    assert stored is not None
    # The error comes back as a plain BaseError with the same five fields, which is what
    # equality compares.
    assert stored.error == error
    assert type(stored.error) is BaseError
    assert isinstance(stored.progress, Progress)
    assert stored.progress.at == T0
    assert isinstance(stored.approval_request, ApprovalRequest)
    assert isinstance(stored.resume, Resume)
    assert (stored.segment_nodes, stored.current_nodes) == (("send",), ("send", "log"))


def test_an_idempotency_key_is_unique_per_tenant(uow_factory: RunsUnitOfWorkFactory) -> None:
    keyed = new_run(idempotency_key="k-1", request_hash="h")
    first = insert(uow_factory, keyed)
    with uow_factory() as uow:
        with pytest.raises(DuplicateIdempotencyKey):
            uow.runs.insert(keyed, new_run_id(), T0)
        # The savepoint keeps the caller's transaction alive after the duplicate.
        uow.runs.insert(new_run(), new_run_id(), T0)
        uow.runs.insert(new_run(), new_run_id(), T0)
        uow.runs.insert(new_run(idempotency_key="k-1", tenant_id=TenantId("b")), new_run_id(), T0)
        uow.commit()
    with uow_factory() as uow:
        assert uow.runs.find_by_key(TenantId("a"), "k-1") == first
        assert uow.runs.find_by_key(TenantId("a"), "k-2") is None
        assert len(uow.runs.list(RunFilter(), 10, None)) == 4


def cron(fire_at: datetime, name: str = "nightly") -> NewRun:
    """A run made by a schedule tick."""
    return new_run(trigger=Trigger.CRON, schedule_name=name, schedule_fire_at=fire_at)


def test_a_unique_violation_that_is_no_duplicate_is_raised_as_it_is(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    run = insert(uow_factory)
    with uow_factory() as uow, pytest.raises(IntegrityError, match="pk_runs"):
        uow.runs.insert(new_run(), run.id, T0)


def test_one_cron_run_per_tick(uow_factory: RunsUnitOfWorkFactory) -> None:
    insert(uow_factory, cron(T0))
    with uow_factory() as uow:
        with pytest.raises(DuplicateScheduleTick):
            uow.runs.insert(cron(T0), new_run_id(), T0)
        uow.runs.insert(cron(T0 + timedelta(days=1)), new_run_id(), T0)
        uow.runs.insert(cron(T0, name="hourly"), new_run_id(), T0)
        uow.commit()


@pytest.mark.parametrize(
    "new",
    [
        new_run(trigger=Trigger.CRON),
        new_run(trigger=Trigger.CRON, schedule_name="nightly"),
        new_run(schedule_name="nightly", schedule_fire_at=T0),
        new_run(schedule_fire_at=T0),
    ],
)
def test_a_cron_run_needs_its_tick_and_an_api_run_has_none(
    uow_factory: RunsUnitOfWorkFactory, new: NewRun
) -> None:
    with uow_factory() as uow, pytest.raises(IntegrityError, match="ck_runs_trigger"):
        uow.runs.insert(new, new_run_id(), T0)


def test_the_state_column_accepts_only_the_eleven_states(
    uow_factory: RunsUnitOfWorkFactory, db_url: str
) -> None:
    run = insert(uow_factory)
    with (
        psycopg.connect(db_url) as connection,
        pytest.raises(psycopg.errors.CheckViolation, match="ck_runs_state"),
    ):
        connection.execute("UPDATE runs SET state = 'paused' WHERE id = %s", (run.id,))


def test_transition_is_guarded_on_state_and_segment(uow_factory: RunsUnitOfWorkFactory) -> None:
    run = put(uow_factory, RunState.RUNNING, update={"segment": 2})
    other = put(uow_factory, RunState.RUNNING, update={"segment": 2})
    done = move(uow_factory, run, RunState.SUCCEEDED, {"finished_at": T0}, segment=2)
    assert done is not None
    assert (done.state, done.finished_at) == (RunState.SUCCEEDED, T0)
    assert move(uow_factory, run, RunState.FAILED, segment=2) is None
    assert move(uow_factory, other, RunState.SUCCEEDED, segment=1) is None
    with uow_factory() as uow:
        assert uow.runs.get(other.id) == other


def test_transition_without_a_segment_is_guarded_on_state_only(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    run = put(uow_factory, RunState.READY)
    dispatched = move(uow_factory, run, RunState.DISPATCHED, {"dispatched_at": T0})
    assert dispatched is not None
    assert dispatched.state is RunState.DISPATCHED
    assert move(uow_factory, run, RunState.DISPATCHED) is None


def test_update_owned_needs_the_running_state_and_the_segment(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    running = put(uow_factory, RunState.RUNNING, update={"segment": 1})
    cancelling = put(uow_factory, RunState.CANCELLING, update={"segment": 1})
    later = T0 + timedelta(seconds=5)
    with uow_factory() as uow:
        assert uow.runs.update_owned(running.id, 1, {"heartbeat_at": later}) is True
        assert uow.runs.update_owned(running.id, 2, {"heartbeat_at": T0}) is False
        assert uow.runs.update_owned(cancelling.id, 1, {"heartbeat_at": later}) is False
        uow.commit()
    with uow_factory() as uow:
        stored = uow.runs.get(running.id)
        assert stored is not None
        assert stored.heartbeat_at == later
        assert uow.runs.get(cancelling.id) == cancelling


def test_select_ready_skips_rows_another_transaction_holds(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    older = put(uow_factory, RunState.READY, at=T0)
    newer = put(uow_factory, RunState.READY, at=T0 + timedelta(seconds=1))
    put(uow_factory, RunState.QUEUED)
    with uow_factory() as first:
        assert [r.id for r in first.runs.select_ready(1)] == [older.id]
        seen: list[Run] = []
        thread = threading.Thread(target=lambda: seen.extend(select_ready_elsewhere(uow_factory)))
        thread.start()
        thread.join()
        assert [r.id for r in seen] == [newer.id]


def select_ready_elsewhere(uow_factory: RunsUnitOfWorkFactory) -> list[Run]:
    """Select ready runs in a second transaction while the first still holds its rows."""
    with uow_factory() as uow:
        return list(uow.runs.select_ready(10))


def test_the_other_selects_pick_the_rows_they_name_oldest_first(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    early, late = T0, T0 + timedelta(seconds=30)
    queued_b = put(uow_factory, RunState.QUEUED, at=late)
    queued_a = put(uow_factory, RunState.QUEUED, at=early)
    put(uow_factory, RunState.QUEUED, new_run(workflow_name="other"))
    due = put(uow_factory, RunState.RETRY_WAIT, update={"retry_at": early})
    put(uow_factory, RunState.RETRY_WAIT, update={"retry_at": late})
    stale_running = put(uow_factory, RunState.RUNNING, update={"heartbeat_at": early})
    stale_cancelling = put(
        uow_factory, RunState.CANCELLING, update={"heartbeat_at": early}, at=late
    )
    put(uow_factory, RunState.RUNNING, update={"heartbeat_at": late})
    put(uow_factory, RunState.SUCCEEDED, update={"heartbeat_at": early})
    sent = put(uow_factory, RunState.DISPATCHED, update={"pool": "2c2m", "dispatched_at": early})
    put(uow_factory, RunState.DISPATCHED, update={"pool": "2c2m", "dispatched_at": late})
    put(uow_factory, RunState.DISPATCHED, update={"pool": "1c0.5m", "dispatched_at": early})
    cutoff = early + timedelta(seconds=1)
    with uow_factory() as uow:
        assert [r.id for r in uow.runs.select_queued("wf", 10)] == [queued_a.id, queued_b.id]
        assert [r.id for r in uow.runs.select_due_retries(cutoff, 10)] == [due.id]
        assert [r.id for r in uow.runs.select_stale(cutoff, 10)] == [
            stale_running.id,
            stale_cancelling.id,
        ]
        assert [r.id for r in uow.runs.select_dispatched_before("2c2m", cutoff, 10)] == [sent.id]
        assert list(uow.runs.workflows_with_queued()) == ["other", "wf"]


def test_queued_and_ready_page_on_the_creation_time_and_the_id(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    """A page starts after the last (created_at, id) of the one before, ties broken by ID."""
    queued = sorted(
        (put(uow_factory, RunState.QUEUED, at=at) for at in (T0, T0, T0 + timedelta(seconds=1))),
        key=lambda run: (run.created_at, run.id),
    )
    ready = sorted(
        (put(uow_factory, RunState.READY, at=at) for at in (T0, T0, T0 + timedelta(seconds=1))),
        key=lambda run: (run.created_at, run.id),
    )
    with uow_factory() as uow:
        first = uow.runs.select_queued("wf", 2)
        after = (first[-1].created_at, first[-1].id)
        rest = uow.runs.select_queued("wf", 2, after)
        assert [r.id for r in [*first, *rest]] == [r.id for r in queued]
        first = uow.runs.select_ready(2)
        rest = uow.runs.select_ready(2, (first[-1].created_at, first[-1].id))
        assert [r.id for r in [*first, *rest]] == [r.id for r in ready]


def test_counts(uow_factory: RunsUnitOfWorkFactory) -> None:
    for state in RunState:
        put(uow_factory, state, update={"segment_nodes": ("a",)})
    put(
        uow_factory,
        RunState.RUNNING,
        new_run(tenant_id=TenantId("b")),
        update={"segment_nodes": ("slot",)},
    )
    put(uow_factory, RunState.RUNNING, new_run(workflow_name="other"))
    with uow_factory() as uow:
        assert uow.runs.count_in_progress("wf", None) == 6
        assert uow.runs.count_in_progress("wf", TenantId("a")) == 5
        assert uow.runs.count_holding_node("wf", "slot", None) == 1
        assert uow.runs.count_holding_node("wf", "slot", TenantId("a")) == 0
        assert uow.runs.count_holding_node("wf", "a", TenantId("a")) == 3


def test_an_unfinished_schedule_run_is_seen_until_it_finishes(
    uow_factory: RunsUnitOfWorkFactory,
) -> None:
    run = insert(uow_factory, cron(T0))
    insert(uow_factory, new_run())
    with uow_factory() as uow:
        assert uow.runs.has_unfinished_schedule_run("wf", "nightly") is True
        assert uow.runs.has_unfinished_schedule_run("wf", "hourly") is False
    move(uow_factory, run, RunState.CANCELLED)
    with uow_factory() as uow:
        assert uow.runs.has_unfinished_schedule_run("wf", "nightly") is False


def test_list_is_newest_first_with_filters_and_a_cursor(uow_factory: RunsUnitOfWorkFactory) -> None:
    first = insert(uow_factory)
    second = put(uow_factory, RunState.READY, new_run(tenant_id=TenantId("b")))
    third = insert(uow_factory, new_run(workflow_name="other"))
    fourth = insert(uow_factory)
    with uow_factory() as uow:
        ids = [r.id for r in uow.runs.list(RunFilter(), 10, None)]
        assert ids == [fourth.id, third.id, second.id, first.id]
        assert [r.id for r in uow.runs.list(RunFilter(), 2, None)] == [fourth.id, third.id]
        assert [r.id for r in uow.runs.list(RunFilter(), 2, third.id)] == [second.id, first.id]
        assert [r.id for r in uow.runs.list(RunFilter(workflow="wf"), 10, None)] == [
            fourth.id,
            second.id,
            first.id,
        ]
        assert [r.id for r in uow.runs.list(RunFilter(state=RunState.READY), 10, None)] == [
            second.id
        ]
        tenant_a = RunFilter(workflow="wf", state=RunState.QUEUED, tenant_id=TenantId("a"))
        assert [r.id for r in uow.runs.list(tenant_a, 10, fourth.id)] == [first.id]


def test_the_history_accepts_only_the_run_events(
    uow_factory: RunsUnitOfWorkFactory, db_url: str
) -> None:
    run = insert(uow_factory)
    with (
        psycopg.connect(db_url) as connection,
        pytest.raises(psycopg.errors.CheckViolation, match="ck_state_history_event"),
    ):
        connection.execute(
            "INSERT INTO state_history (id, run_id, event, from_state, to_state, at, detail)"
            " VALUES (gen_random_uuid(), %s, 'pause', 'queued', 'ready', now(), '{}')",
            (run.id,),
        )
