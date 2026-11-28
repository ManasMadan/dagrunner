"""Creating runs and submitting them, against a real Postgres."""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.clock import SystemClock
from core.types import TenantId
from modules.graph.services.shape_of import shape_of
from modules.runs import (
    IdempotencyConflict,
    Run,
    RunFilter,
    RunState,
    RunsUnitOfWork,
    SubmitRequest,
    SubmitResult,
    Trigger,
)
from modules.runs.repositories.run_repository import PostgresRunRepository
from modules.runs.services.run_creator import RunCreator
from modules.runs.services.submit_run_service import SubmitRun
from modules.workflows import InvalidInput, UnknownVersion, UnknownWorkflow
from modules.workflows.workflows_module import build_register_workflows
from tests.support.after_commit import broken
from tests.support.builders import new_run
from tests.support.fakes import FakeClock
from tests.support.registration import DEFAULTS, POOLS, WORKFLOWS, register_samples

pytestmark = pytest.mark.integration

JSON_OBJECT = TypeAdapter(dict[str, object])

type Factory = Callable[[], PostgresUnitOfWork]

REQUEST = SubmitRequest(
    workflow="linear",
    version=None,
    tenant_id=TenantId("a"),
    input={"ran": []},
    idempotency_key=None,
    traceparent=None,
)
KEYED = replace(REQUEST, idempotency_key="order-7")


class Recorder:
    """A run-created listener that keeps what it was told."""

    def __init__(self) -> None:
        """Start with nothing heard."""
        self.runs: list[Run] = []

    def on_created(self, uow: RunsUnitOfWork, run: Run) -> None:
        """Keep the run."""
        self.runs.append(run)


class Admissions:
    """Stands in for `AdmitRuns`: records each call and what was committed by then."""

    def __init__(self, uow_factory: Factory) -> None:
        """Read through `uow_factory`, outside the submit's own transaction."""
        self._uow_factory = uow_factory
        self.calls: list[tuple[str, int]] = []

    def __call__(self, workflow_name: str) -> None:
        """Record the workflow and how many of its runs another transaction can see."""
        self.calls.append((workflow_name, count_runs(self._uow_factory)))


class Gate:
    """Holds the first two idempotency lookups until both have read, so both miss."""

    def __init__(self) -> None:
        """Let two lookups meet; later ones pass straight through."""
        self._barrier = threading.Barrier(2)
        self._lock = threading.Lock()
        self._calls = 0

    def wait(self) -> None:
        """Wait for the other thread, on the first two calls only."""
        with self._lock:
            self._calls += 1
            held = self._calls <= 2
        if held:
            self._barrier.wait(timeout=10)


class GatedRuns(PostgresRunRepository):
    """The run repository with its key lookups held at a gate."""

    def __init__(self, session: Session, gate: Gate) -> None:
        """Use `session` and wait at `gate` after each lookup."""
        super().__init__(session)
        self._gate = gate

    def find_by_key(self, tenant_id: TenantId, key: str) -> Run | None:
        """Look the key up, then wait for the other submit to have looked too."""
        found = super().find_by_key(tenant_id, key)
        self._gate.wait()
        return found


def count_runs(uow_factory: Factory) -> int:
    """Count every run."""
    with uow_factory() as uow:
        return len(uow.runs.list(RunFilter(), 100, None))


@pytest.fixture
def admissions(uow_factory: Factory) -> Admissions:
    """The admit callback, with the samples registered."""
    register_samples(uow_factory)
    return Admissions(uow_factory)


@pytest.fixture
def submit(uow_factory: Factory, clock: FakeClock, admissions: Admissions) -> SubmitRun:
    """SubmitRun over the registered samples."""
    return SubmitRun(uow_factory, RunCreator(clock), admissions)


def test_a_created_run_is_announced_to_the_created_listeners(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """A created run is queued at the clock's time and announced to the listeners."""
    recorder = Recorder()
    with uow_factory() as uow:
        run = RunCreator(clock, [recorder]).create(uow, new_run())
        uow.commit()
    assert recorder.runs == [run]
    assert (run.state, run.created_at) == (RunState.QUEUED, clock.now())


def test_a_run_that_arrives_without_a_traceparent_gets_one_from_the_creator(
    uow_factory: Factory, clock: FakeClock
) -> None:
    """A run without a traceparent gets a new one; one that has one keeps it."""
    creator = RunCreator(clock, new_traceparent=lambda: "00-fresh-01")
    with uow_factory() as uow:
        fresh = creator.create(uow, new_run())
        kept = creator.create(uow, new_run(traceparent="00-caller-01"))
        bare = RunCreator(clock).create(uow, new_run())
    assert (fresh.traceparent, kept.traceparent, bare.traceparent) == (
        "00-fresh-01",
        "00-caller-01",
        None,
    )


def test_submit_creates_a_queued_run_and_admits_after_the_commit(
    submit: SubmitRun, admissions: Admissions, uow_factory: Factory, clock: FakeClock
) -> None:
    """A submit creates a queued run and asks for admission once it is committed."""
    result = submit.execute(replace(REQUEST, traceparent="00-abc-01"))
    run = result.run
    assert (result.replayed, run.state, run.workflow_name, run.workflow_version) == (
        False,
        RunState.QUEUED,
        "linear",
        1,
    )
    assert (run.tenant_id, run.input, run.trigger, run.traceparent, run.created_at) == (
        TenantId("a"),
        {"ran": []},
        Trigger.API,
        "00-abc-01",
        clock.now(),
    )
    assert admissions.calls == [("linear", 1)]  # the run was committed before admit ran
    with uow_factory() as uow:
        assert uow.runs.get(run.id) == run


def test_submit_pins_the_latest_version_unless_one_is_named(
    submit: SubmitRun, uow_factory: Factory
) -> None:
    """A run is pinned to the version named, else the latest."""
    register = build_register_workflows(uow_factory, POOLS, DEFAULTS, SystemClock(), shape_of)
    register.execute([WORKFLOWS / "next" / "versioned.yaml"])
    latest = submit.execute(replace(REQUEST, workflow="versioned"))
    pinned = submit.execute(replace(REQUEST, workflow="versioned", version=1))
    assert (latest.run.workflow_version, pinned.run.workflow_version) == (2, 1)


@pytest.mark.parametrize(
    ("workflow", "version", "error"),
    [
        ("nobody", None, UnknownWorkflow),
        ("nobody", 1, UnknownWorkflow),
        ("linear", 7, UnknownVersion),
    ],
)
def test_an_unknown_workflow_or_version_is_refused(
    submit: SubmitRun,
    admissions: Admissions,
    uow_factory: Factory,
    workflow: str,
    version: int | None,
    error: type[Exception],
) -> None:
    """An unknown workflow or version creates no run and admits nothing."""
    with pytest.raises(error):
        submit.execute(replace(REQUEST, workflow=workflow, version=version))
    assert (count_runs(uow_factory), admissions.calls) == (0, [])


def test_an_input_that_breaks_the_input_schema_is_refused(
    submit: SubmitRun, admissions: Admissions, uow_factory: Factory
) -> None:
    """The `typed` sample declares its input; one that does not fit creates no run."""
    with pytest.raises(InvalidInput, match="count"):
        submit.execute(replace(REQUEST, workflow="typed"))
    assert (count_runs(uow_factory), admissions.calls) == (0, [])
    fits = submit.execute(replace(REQUEST, workflow="typed", input={"ran": [], "count": 1}))
    assert fits.run.workflow_name == "typed"


def test_the_same_key_and_body_return_the_first_run(
    submit: SubmitRun, admissions: Admissions, uow_factory: Factory
) -> None:
    """A repeated idempotent request gets the first run back, marked as a replay."""
    first, second = submit.execute(KEYED), submit.execute(KEYED)
    assert (second.run, second.replayed, first.replayed, count_runs(uow_factory)) == (
        first.run,
        True,
        False,
        1,
    )
    assert first.run.idempotency_key == "order-7"
    assert admissions.calls == [("linear", 1)]  # a repeat makes no run, so admits nothing


@pytest.mark.parametrize(
    "other",
    [
        replace(KEYED, input={"ran": ["x"]}),
        replace(KEYED, version=1),  # the version as sent, so "latest" and "1" differ
        replace(KEYED, workflow="gated"),
    ],
)
def test_the_same_key_with_another_body_conflicts(
    submit: SubmitRun, uow_factory: Factory, other: SubmitRequest
) -> None:
    """A key used again for a different request is a conflict."""
    submit.execute(KEYED)
    with pytest.raises(IdempotencyConflict) as error:
        submit.execute(other)
    assert error.value.key == "order-7"
    assert count_runs(uow_factory) == 1


def test_the_same_key_for_another_tenant_is_a_new_run(
    submit: SubmitRun, uow_factory: Factory
) -> None:
    """Keys are per tenant, so another tenant's same key makes a new run."""
    first = submit.execute(KEYED)
    other = submit.execute(replace(KEYED, tenant_id=TenantId("b")))
    assert (other.replayed, other.run.id != first.run.id, count_runs(uow_factory)) == (
        False,
        True,
        2,
    )


def test_two_first_submits_with_one_key_create_one_run(
    uow_factory: Factory, clock: FakeClock, admissions: Admissions
) -> None:
    """Two first submits racing with one key make one run; the loser is answered as a repeat."""
    gate = Gate()

    def gated() -> PostgresUnitOfWork:
        uow = uow_factory()
        uow.runs = GatedRuns(uow.session, gate)
        return uow

    submit = SubmitRun(gated, RunCreator(clock), admissions)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(submit.execute, KEYED) for _ in range(2)]
        results: list[SubmitResult] = [future.result(timeout=30) for future in futures]
    assert sorted(result.replayed for result in results) == [False, True]
    assert results[0].run.id == results[1].run.id
    assert count_runs(uow_factory) == 1


def test_a_failed_admit_after_the_commit_is_logged_and_passed_over(
    uow_factory: Factory, clock: FakeClock, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run is committed and returned; the scheduler's backup job admits it later."""
    register_samples(uow_factory)
    result = SubmitRun(uow_factory, RunCreator(clock), broken).execute(REQUEST)
    assert result.run.state is RunState.QUEUED
    with uow_factory() as uow:
        assert uow.runs.get(result.run.id) == result.run
    assert '"admit_after_submit_failed"' in capsys.readouterr().out


def submitted_lines(out: str) -> list[dict[str, object]]:
    """The `run_submitted` lines among what was written to stdout."""
    lines = [JSON_OBJECT.validate_json(line) for line in out.splitlines() if line.startswith("{")]
    return [line for line in lines if line["event"] == "run_submitted"]


def test_each_submit_logs_the_run_it_got_and_whether_it_was_a_repeat(
    submit: SubmitRun, capsys: pytest.CaptureFixture[str]
) -> None:
    """A first submit and its repeat each write one `run_submitted` line naming the same run."""
    first = submit.execute(KEYED)
    submit.execute(KEYED)
    lines = submitted_lines(capsys.readouterr().out)
    expected = {
        "run_id": str(first.run.id),
        "workflow": "linear",
        "version": first.run.workflow_version,
        "tenant_id": "a",
    }
    assert [{key: line[key] for key in expected} for line in lines] == [expected, expected]
    assert [line["repeat"] for line in lines] == [False, True]
