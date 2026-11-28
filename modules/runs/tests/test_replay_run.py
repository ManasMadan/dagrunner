"""Replaying a failed run, against a real Postgres with the sample workflows registered."""

from collections.abc import Callable

import pytest

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.errors import BaseError
from core.statemachine import InvalidTransition
from core.types import new_run_id
from modules.runs import Run, RunEvent, RunNotFound, RunState, RunUpdate
from modules.runs.runs_module import build_transitioner
from modules.runs.services.replay_run_service import ReplayRun
from tests.support.after_commit import AfterCommitCalls, broken
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]

Q, R, S, RJ, CD = (
    RunState.QUEUED,
    RunState.RUNNING,
    RunState.SUCCEEDED,
    RunState.REJECTED,
    RunState.CANCELLED,
)
ERROR = BaseError("connection reset", type="ConnectionError")


class Harness:
    """`ReplayRun` with what a test needs beside it."""

    def __init__(self, uow_factory: Factory, clock: FakeClock) -> None:
        """Register the samples and build the operation with a recording admit."""
        register_samples(uow_factory, clock)
        self.uow_factory = uow_factory
        self.clock = clock
        self.runs = RunStates(uow_factory, build_transitioner(clock), clock)
        self.calls = AfterCommitCalls(uow_factory)
        self.replay = ReplayRun(uow_factory, build_transitioner(clock), self.calls.admit)

    def failed(self) -> Run:
        """A run that failed at node `b` after using up its attempts there."""
        running = self.runs.running(nodes=("b",))
        update: RunUpdate = {
            "error": ERROR,
            "finished_at": self.clock.now(),
            "node_attempts": {"b": 3},
            "segment_attempts": 1,
        }
        return self.runs.fire(running, RunEvent.FAIL, update)

    def in_state(self, state: RunState) -> Run:
        """A run walked to `state` by the events the platform fires."""
        if state is Q:
            return self.runs.queued()
        if state is RJ:
            return self.runs.fire(self.runs.paused(), RunEvent.REJECT)
        if state is CD:
            return self.runs.fire(self.runs.queued(), RunEvent.CANCEL)
        running = self.runs.running()
        return running if state is R else self.runs.fire(running, RunEvent.SUCCEED)


@pytest.fixture
def h(uow_factory: Factory, clock: FakeClock) -> Harness:
    """The harness on the test's database."""
    return Harness(uow_factory, clock)


def test_replay_queues_a_failed_run_again_and_asks_for_admission(h: Harness) -> None:
    """The run is queued at the node that failed, with its failure cleared, and its workflow's
    admission is asked for once that is committed."""
    failed = h.failed()
    run = h.replay.execute(failed.id)
    assert (run.state, run.error, run.finished_at, run.node_attempts) == (Q, None, None, {})
    assert run.segment_attempts == 0
    assert (run.pool, run.segment_nodes, run.segment) == (failed.pool, ("b",), failed.segment)
    assert h.runs.read(run) == run
    assert h.runs.events(run)[-1] == "replay"
    assert (h.calls.calls, h.calls.seen) == (["admit:linear"], [(Q,)])


@pytest.mark.parametrize("state", [Q, R, S, RJ, CD])
def test_replay_is_refused_unless_the_run_failed(h: Harness, state: RunState) -> None:
    """Only `failed` can be replayed; the run is left as it is and nothing is admitted."""
    run = h.in_state(state)
    with pytest.raises(InvalidTransition) as err:
        h.replay.execute(run.id)
    assert err.value.state is state
    assert h.runs.read(run) == run
    assert h.calls.calls == []


def test_replaying_an_unknown_run_is_refused(h: Harness) -> None:
    """There is no run to replay."""
    with pytest.raises(RunNotFound):
        h.replay.execute(new_run_id())


def test_a_failed_admit_after_the_commit_is_logged_and_passed_over(
    h: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    """The replay is committed; the backup job admits the run later."""
    replay = ReplayRun(h.uow_factory, build_transitioner(h.clock), broken)
    run = replay.execute(h.failed().id)
    assert h.runs.read(run).state is Q
    assert '"admit_after_replay_failed"' in capsys.readouterr().out
