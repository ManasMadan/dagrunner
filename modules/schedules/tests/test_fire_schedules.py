"""Firing due schedule entries, against a real Postgres with the sample workflows registered.

The samples register at 2026-11-27 09:00 on the fake clock, so the `versioned` entries first
fire at `hourly` 10:00 that day, `nightly` 02:00 the next and `weekly` 03:00 on Monday the 30th.
"""

import threading
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from structlog.testing import capture_logs

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.types import TenantId, new_run_id
from modules.graph.services.shape_of import shape_of
from modules.runs import NewRun, Run, RunCreator, RunEvent, RunFilter, RunState, Trigger
from modules.runs.runs_module import build_transitioner
from modules.schedules.services.fire_schedules_service import FireSchedules
from modules.workflows import Schedule
from modules.workflows.workflows_module import build_register_workflows
from tests.support.fakes import FakeClock
from tests.support.registration import DEFAULTS, POOLS, WORKFLOWS, register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]

VERSIONED_2 = WORKFLOWS / "next" / "versioned.yaml"


def at(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    """A time in November 2026, UTC."""
    return datetime(2026, 11, day, hour, minute, second, tzinfo=UTC)


class Harness:
    """`FireSchedules` on the samples, with its admit calls recorded."""

    def __init__(self, uow_factory: Factory, clock: FakeClock) -> None:
        """Register the samples now and build the operation."""
        register_samples(uow_factory, clock)
        self.uow_factory = uow_factory
        self.clock = clock
        self.admitted: list[str] = []
        self.fire = self.build()
        self.runs = RunStates(uow_factory, build_transitioner(clock), clock)

    def build(self, admit: Callable[[str], object] | None = None) -> FireSchedules:
        """Build the operation; admitting is recorded unless `admit` is given."""
        creator = RunCreator(self.clock)
        return FireSchedules(self.uow_factory, creator, self.clock, admit or self.admitted.append)

    def move_to(self, when: datetime) -> None:
        """Move the fake clock forward to `when`."""
        self.clock.advance((when - self.clock.now()).total_seconds())

    def cron_runs(self) -> list[Run]:
        """Every cron run, oldest first."""
        with self.uow_factory() as uow:
            runs = uow.runs.list(RunFilter(), 100, None)
        return [run for run in reversed(runs) if run.trigger is Trigger.CRON]

    def next_fire(self, name: str, workflow: str = "versioned") -> datetime:
        """When an entry fires next."""
        with self.uow_factory() as uow:
            entries = {s.name: s for s in uow.schedules.for_workflow(workflow)}
        return entries[name].next_fire_at

    def finish(self, run: Run, event: RunEvent) -> Run:
        """Walk a queued run through a segment and end it with `event`."""
        admitted = self.runs.fire(run, RunEvent.ADMIT, {"pool": "1c0.5m", "segment_nodes": ("a",)})
        dispatched = self.runs.fire(
            admitted, RunEvent.DISPATCH, {"dispatched_at": self.clock.now()}
        )
        return self.runs.fire(
            self.runs.claimed(dispatched), event, {"finished_at": self.clock.now()}
        )


@pytest.fixture
def h(uow_factory: Factory, clock: FakeClock) -> Harness:
    """The harness on the test's database."""
    return Harness(uow_factory, clock)


def test_a_due_entry_creates_one_cron_run_and_moves_on(h: Harness) -> None:
    """The entry due at 10:00 makes one queued cron run with its tenant and input."""
    h.move_to(at(27, 10, 0, 5))
    assert h.fire.execute() == 1
    [run] = h.cron_runs()
    assert (run.state, run.schedule_name, run.schedule_fire_at) == (
        RunState.QUEUED,
        "hourly",
        at(27, 10),
    )
    assert (run.workflow_name, run.tenant_id, run.input) == ("versioned", "a", {"ran": []})
    assert (run.idempotency_key, run.request_hash) == (None, None)
    assert h.next_fire("hourly") == at(27, 11)
    assert h.admitted == ["versioned"]


def test_nothing_is_due_before_the_first_tick(h: Harness) -> None:
    """Before 10:00 nothing fires and nothing is admitted."""
    h.move_to(at(27, 9, 59, 59))
    assert h.fire.execute() == 0
    assert (h.cron_runs(), h.admitted, h.next_fire("hourly")) == ([], [], at(27, 10))


def test_three_missed_ticks_give_one_catch_up_run(h: Harness) -> None:
    """Down from 10:00 to 13:05: one run for the oldest tick, then the next tick after now."""
    h.move_to(at(27, 13, 5))
    assert h.fire.execute() == 1
    assert [run.schedule_fire_at for run in h.cron_runs()] == [at(27, 10)]
    assert h.next_fire("hourly") == at(27, 14)
    assert h.fire.execute() == 0


def test_a_tick_is_skipped_while_that_entrys_last_run_is_unfinished(h: Harness) -> None:
    """The 11:00 tick passes while the 10:00 run is still queued, and the entry moves on."""
    h.move_to(at(27, 10, 0, 5))
    h.fire.execute()
    h.move_to(at(27, 11, 0, 5))
    assert h.fire.execute() == 0
    assert len(h.cron_runs()) == 1
    assert (h.next_fire("hourly"), h.admitted) == (at(27, 12), ["versioned"])


@pytest.mark.parametrize("event", [RunEvent.FAIL, RunEvent.SUCCEED])
def test_a_finished_run_does_not_block_the_next_tick(h: Harness, event: RunEvent) -> None:
    """Once the 10:00 run has failed or succeeded, the 11:00 tick fires."""
    h.move_to(at(27, 10, 0, 5))
    h.fire.execute()
    [first] = h.cron_runs()
    h.finish(first, event)
    h.move_to(at(27, 11, 0, 5))
    assert h.fire.execute() == 1
    assert [run.schedule_fire_at for run in h.cron_runs()] == [at(27, 10), at(27, 11)]


def test_two_entries_do_not_block_each_other(h: Harness) -> None:
    """`nightly` fires at 02:00 although `hourly`'s run is unfinished."""
    h.move_to(at(27, 10, 0, 5))
    h.fire.execute()
    h.move_to(at(28, 2, 0, 5))
    assert h.fire.execute() == 1
    assert [(r.schedule_name, r.schedule_fire_at) for r in h.cron_runs()] == [
        ("hourly", at(27, 10)),
        ("nightly", at(28, 2)),
    ]
    assert (h.next_fire("hourly"), h.next_fire("nightly")) == (at(28, 3), at(29, 2))


def test_two_entries_due_together_fire_together_and_admit_once(h: Harness) -> None:
    """Both entries of a workflow fire in one pass, and the workflow is admitted once."""
    h.move_to(at(28, 2, 0, 5))
    assert h.fire.execute() == 2
    assert sorted(run.schedule_name or "" for run in h.cron_runs()) == ["hourly", "nightly"]
    assert h.admitted == ["versioned"]


def test_two_schedulers_firing_together_create_one_run(h: Harness) -> None:
    """Two schedulers firing at the same moment make exactly one run for the tick."""
    h.move_to(at(27, 10, 0, 5))
    others = [h.build(), h.build()]
    barrier = threading.Barrier(len(others))
    counts: list[int] = []

    def fire(operation: FireSchedules) -> None:
        barrier.wait()
        counts.append(operation.execute())

    threads = [threading.Thread(target=fire, args=(op,)) for op in others]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(counts) == [0, 1]
    assert [run.schedule_fire_at for run in h.cron_runs()] == [at(27, 10)]


def test_a_tick_another_scheduler_already_made_is_passed_over(h: Harness) -> None:
    """A run already made for the tick wins on the unique index; the entry still moves on."""
    h.move_to(at(27, 10, 0, 5))
    tick = NewRun(
        workflow_name="versioned",
        workflow_version=1,
        tenant_id=TenantId("a"),
        input={"ran": []},
        idempotency_key=None,
        request_hash=None,
        trigger=Trigger.CRON,
        schedule_name="hourly",
        schedule_fire_at=at(27, 10),
        traceparent=None,
        segment_nodes=("a",),
    )
    with h.uow_factory() as uow:
        made = uow.runs.insert(tick, new_run_id(), h.clock.now())
        uow.commit()
    h.runs.fire(made, RunEvent.CANCEL, {"finished_at": h.clock.now()})
    assert h.fire.execute() == 0
    assert ([run.id for run in h.cron_runs()], h.admitted) == ([made.id], [])
    assert h.next_fire("hourly") == at(27, 11)


def test_a_cron_run_starts_on_the_latest_version(h: Harness) -> None:
    """After version 2 is loaded, its `hourly` entry (half past) makes a version 2 run."""
    register = build_register_workflows(h.uow_factory, POOLS, DEFAULTS, h.clock, shape_of)
    register.execute([VERSIONED_2])
    h.move_to(at(27, 9, 30, 5))
    assert h.fire.execute() == 1
    [run] = h.cron_runs()
    assert (run.schedule_name, run.workflow_version) == ("hourly", 2)


def test_an_entry_whose_workflow_is_gone_is_logged_and_moves_on(h: Harness) -> None:
    """An entry with no workflow behind it makes no run and does not hold up the others."""
    with h.uow_factory() as uow:
        uow.schedules.upsert(Schedule("ghost", "x", "0 * * * *", TenantId("a"), {}, at(27, 9, 30)))
        uow.commit()
    h.move_to(at(27, 10, 0, 5))
    with capture_logs() as logs:
        assert h.fire.execute() == 1
    assert [run.schedule_name for run in h.cron_runs()] == ["hourly"]
    assert h.next_fire("x", workflow="ghost") == at(27, 11)
    assert [e["event"] for e in logs if e["log_level"] == "error"] == ["schedule_without_workflow"]


def test_a_failed_admit_is_logged_and_the_run_stays(h: Harness) -> None:
    """Admitting comes after the commit; if it fails the run is kept and the backup job admits."""

    def broken(workflow_name: str) -> None:
        raise RuntimeError(f"no admit for {workflow_name}")

    h.move_to(at(27, 10, 0, 5))
    with capture_logs() as logs:
        assert h.build(broken).execute() == 1
    assert len(h.cron_runs()) == 1
    assert [e["event"] for e in logs] == ["admit_after_fire_failed"]
