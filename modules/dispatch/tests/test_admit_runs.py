"""Admitting queued runs under the workflow limits, against a real Postgres."""

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from sqlalchemy.orm import Session

from apps.platform import Platform
from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.errors import BaseError
from core.types import RunId
from modules.dispatch import AdmitRuns
from modules.dispatch.dispatch_module import build_admit_runs
from modules.dispatch.dto.limit_demand_dto import LimitDemand
from modules.dispatch.services.limit_gate import LimitGate
from modules.graph.services.shape_of import shape_of
from modules.runs import Run, RunEvent, RunState
from modules.runs.repositories.run_repository import PostgresRunRepository
from modules.workflows import RegisterWorkflows, WorkflowSnapshot
from modules.workflows.workflows_module import build_register_workflows
from tests.support.meeting import Meeting
from tests.support.moves import fire, queue_run, read
from tests.support.registration import DEFAULTS, POOLS, WORKFLOWS

pytestmark = pytest.mark.integration


class Dispatches:
    """Stands in for `DispatchRuns`: records how many runs were committed `ready` at each call."""

    def __init__(self, platform: Platform) -> None:
        """Read through the platform's units of work, outside the admit's own transaction."""
        self._platform = platform
        self.calls: list[int] = []

    def __call__(self) -> None:
        """Record how many runs another transaction sees as ready."""
        with self._platform.uow_factory() as uow:
            self.calls.append(len(uow.runs.select_ready(100)))


class MeetingRuns(PostgresRunRepository):
    """The run repository with the first two queued selects held until both have read."""

    def __init__(self, session: Session, meeting: Meeting) -> None:
        """Use `session` and wait at `meeting` after each queued select."""
        super().__init__(session)
        self._meeting = meeting

    def select_queued(
        self, workflow_name: str, limit: int, after: tuple[datetime, RunId] | None = None
    ) -> Sequence[Run]:
        """Read the queued runs, then wait for the other admit to have read its own."""
        found = super().select_queued(workflow_name, limit, after)
        self._meeting.wait()
        return found


@pytest.fixture
def dispatches(platform: Platform) -> Dispatches:
    """The dispatch callback, recording instead of dispatching, so admitted runs stay ready."""
    return Dispatches(platform)


@pytest.fixture
def admit(platform: Platform, dispatches: Dispatches) -> AdmitRuns:
    """AdmitRuns over the registered samples, with dispatch recorded."""
    return build_admit_runs(platform.uow_factory, platform.transitioner, dispatches)


def states(platform: Platform, runs: Sequence[Run]) -> list[RunState]:
    """Each run's state now."""
    return [read(platform, run).state for run in runs]


def test_admit_fills_the_workflow_limit_oldest_first(platform: Platform, admit: AdmitRuns) -> None:
    """With `max_runs` 2 and three queued, the two oldest are admitted and the third waits."""
    runs = [queue_run(platform, "limited", tenant) for tenant in ("a", "b", "c")]
    assert admit.execute("limited") == 2
    assert states(platform, runs) == [RunState.READY, RunState.READY, RunState.QUEUED]


def test_admit_sets_the_pool_and_the_entry_nodes(platform: Platform, admit: AdmitRuns) -> None:
    """An admitted run is ready on its entry nodes' pool, to start at the entry nodes."""
    run = queue_run(platform, "two_pools")
    admit.execute("two_pools")
    admitted = read(platform, run)
    assert (admitted.state, admitted.pool, admitted.segment_nodes) == (
        RunState.READY,
        "1c0.5m",
        ("split",),
    )


def test_a_tenant_at_its_limit_does_not_hold_back_other_tenants(
    platform: Platform, admit: AdmitRuns
) -> None:
    """Tenant a may have one run in progress and b two: a's second waits, the rest go."""
    runs = [queue_run(platform, "tenant_limited", tenant) for tenant in ("a", "a", "b", "b", "c")]
    assert admit.execute("tenant_limited") == 4
    assert states(platform, runs) == [
        RunState.READY,
        RunState.QUEUED,
        RunState.READY,
        RunState.READY,
        RunState.READY,
    ]


def test_a_full_workflow_limit_holds_back_everyone_behind(
    platform: Platform, admit: AdmitRuns
) -> None:
    """Once `max_runs` is reached, no tenant's run is admitted until a slot frees up."""
    first = [queue_run(platform, "limited", tenant) for tenant in ("a", "a")]
    admit.execute("limited")
    later = [queue_run(platform, "limited", tenant) for tenant in ("b", "c")]
    assert admit.execute("limited") == 0
    assert states(platform, [*first, *later]) == [
        RunState.READY,
        RunState.READY,
        RunState.QUEUED,
        RunState.QUEUED,
    ]


def test_a_tenant_at_its_limit_does_not_starve_the_runs_behind_its_page(
    platform: Platform, dispatches: Dispatches
) -> None:
    """Tenant a fills whole pages with runs at its limit; tenant b's run behind them still goes."""
    queue_run(platform, "tenant_limited", "a")
    build_admit_runs(platform.uow_factory, platform.transitioner, dispatches).execute()
    waiting = [queue_run(platform, "tenant_limited", "a") for _ in range(3)]
    behind = queue_run(platform, "tenant_limited", "b")
    admit = build_admit_runs(platform.uow_factory, platform.transitioner, dispatches, batch=2)
    assert admit.execute("tenant_limited") == 1
    assert states(platform, [*waiting, behind]) == [*[RunState.QUEUED] * 3, RunState.READY]


def test_a_full_limit_holds_back_only_the_runs_it_covers(
    platform: Platform, admit: AdmitRuns
) -> None:
    """Version 1 allows two runs in progress and version 2 three, counted together by name.

    With two in progress, version 1's runs wait, and a version 2 run behind them is admitted.
    """
    register: RegisterWorkflows = build_register_workflows(
        platform.uow_factory, POOLS, DEFAULTS, platform.clock, shape_of
    )
    register.execute([WORKFLOWS / "next" / "limited.yaml"])
    first = [queue_run(platform, "limited") for _ in range(2)]
    admit.execute("limited")
    held = [queue_run(platform, "limited") for _ in range(2)]
    roomier = queue_run(platform, "limited", version=2)
    assert admit.execute("limited") == 1
    assert states(platform, [*first, *held, roomier]) == [
        RunState.READY,
        RunState.READY,
        RunState.QUEUED,
        RunState.QUEUED,
        RunState.READY,
    ]


def test_two_admits_at_once_do_not_pass_the_limit(platform: Platform) -> None:
    """Two admits holding different queued runs take turns on the limit's lock.

    One run is in progress and `max_runs` is 2, so only one of the two may be admitted. Both
    have read their queued run before either counts, so without the lock both would see one
    run in progress and both would admit.
    """
    first = queue_run(platform, "limited")
    build_admit_runs(platform.uow_factory, platform.transitioner, lambda: None).execute("limited")
    runs = [first, *(queue_run(platform, "limited") for _ in range(2))]
    meeting = Meeting()

    def meeting_uow() -> PostgresUnitOfWork:
        uow = platform.uow_factory()
        uow.runs = MeetingRuns(uow.session, meeting)
        return uow

    admit = build_admit_runs(meeting_uow, platform.transitioner, lambda: None, batch=1)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(admit.execute, "limited") for _ in range(2)]
        moved = sorted(future.result(timeout=30) for future in futures)
    assert moved == [0, 1]
    assert sorted(states(platform, runs)) == sorted(
        [RunState.READY, RunState.READY, RunState.QUEUED]
    )


def test_admit_dispatches_after_the_commit(
    platform: Platform, admit: AdmitRuns, dispatches: Dispatches
) -> None:
    """Dispatch is asked for once, after the admitted run is committed."""
    queue_run(platform, "linear")
    admit.execute("linear")
    assert dispatches.calls == [1]


def test_admit_with_no_workflow_named_admits_every_workflow(
    platform: Platform, admit: AdmitRuns, dispatches: Dispatches
) -> None:
    """With no workflow named, every workflow with queued runs gets its pass, then one dispatch."""
    runs = [queue_run(platform, workflow) for workflow in ("linear", "gated")]
    assert admit.execute() == 2
    assert states(platform, runs) == [RunState.READY, RunState.READY]
    assert dispatches.calls == [2]


def test_a_run_whose_version_is_not_registered_is_left_queued(
    platform: Platform, admit: AdmitRuns
) -> None:
    """A run pinned to a version with no snapshot is skipped, not lost, and the runs behind go."""
    stray = queue_run(platform, "linear", version=7)
    behind = queue_run(platform, "linear")
    assert admit.execute("linear") == 1
    assert states(platform, [stray, behind]) == [RunState.QUEUED, RunState.READY]


class BrokenFor:
    """A limit rule that raises for one run, as a broken row would, and puts no limit on others."""

    def __init__(self, broken: Run) -> None:
        """Raise for `broken`."""
        self._broken = broken.id

    def demand(self, run: Run, snapshot: WorkflowSnapshot) -> LimitDemand | None:
        """Raise for the broken run; no limit for any other."""
        if run.id == self._broken:
            raise BaseError("this run cannot be checked")
        return None


def test_a_run_that_raises_does_not_stop_the_runs_behind_it(
    platform: Platform, dispatches: Dispatches
) -> None:
    """The oldest queued run raises on every pass; it is logged and the run behind it goes."""
    broken, behind = queue_run(platform, "linear"), queue_run(platform, "linear")
    admit = AdmitRuns(
        platform.uow_factory, platform.transitioner, LimitGate([BrokenFor(broken)]), dispatches
    )
    assert admit.execute("linear") == 1
    assert states(platform, [broken, behind]) == [RunState.QUEUED, RunState.READY]
    assert dispatches.calls == [1]


class MovedBeforeAdmit:
    """A unit-of-work factory that runs `move` just before the first per-run transaction.

    Admitting one named workflow opens one transaction to read a page and then one per run, so
    the second unit of work handed out is the first run's own.
    """

    def __init__(self, platform: Platform, move: Callable[[], object]) -> None:
        """Hand out the platform's units of work, running `move` once before the second."""
        self._platform = platform
        self._move = move
        self._handed_out = 0

    def __call__(self) -> PostgresUnitOfWork:
        """Return a fresh unit of work, after the move when it is the second one."""
        self._handed_out += 1
        if self._handed_out == 2:
            self._move()
        return self._platform.uow_factory()


def test_a_run_that_left_queued_after_it_was_read_is_not_admitted(platform: Platform) -> None:
    """A run cancelled between the page read and its admission is neither counted nor moved."""
    run = queue_run(platform, "linear")
    moved = MovedBeforeAdmit(platform, lambda: fire(platform, run, RunEvent.CANCEL))
    admit = build_admit_runs(moved, platform.transitioner, lambda: None)
    assert admit.execute("linear") == 0
    assert read(platform, run).state is RunState.CANCELLED


def test_a_run_replayed_meanwhile_is_admitted_at_its_new_nodes(platform: Platform) -> None:
    """A run read queued at its entry node, then sent on, failed at `heavy` and replayed in the
    meantime, is admitted to the large pool that runs `heavy`, not the entry node's pool.
    """
    run = queue_run(platform, "two_pools")

    def elsewhere() -> None:
        fire(platform, run, RunEvent.ADMIT, {"pool": "1c0.5m"})
        fire(platform, run, RunEvent.DISPATCH)
        claimed = fire(platform, run, RunEvent.CLAIM, {"segment": run.segment + 1})
        fire(platform, claimed, RunEvent.HAND_OFF, {"pool": "2c2m", "segment_nodes": ("heavy",)})
        fire(platform, run, RunEvent.DISPATCH)
        again = fire(platform, run, RunEvent.CLAIM, {"segment": claimed.segment + 1})
        fire(platform, again, RunEvent.FAIL)
        fire(platform, run, RunEvent.REPLAY)

    admit = build_admit_runs(
        MovedBeforeAdmit(platform, elsewhere), platform.transitioner, lambda: None
    )
    assert admit.execute("two_pools") == 1
    admitted = read(platform, run)
    assert (admitted.state, admitted.pool, admitted.segment_nodes) == (
        RunState.READY,
        "2c2m",
        ("heavy",),
    )
