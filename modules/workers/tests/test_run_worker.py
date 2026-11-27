"""The worker loop, with a fake child, a fake consumer and recording fakes of the operations."""

import subprocess
import sys
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import structlog

from core.broker import BrokerUnavailable, Delivery, RunMessage
from core.errors import BaseError
from core.process import HealthFile, ShutdownFlag
from core.types import RunId
from modules.runs import (
    Finished,
    Heartbeat,
    NodeFailed,
    Run,
    RunState,
    SegmentOutcome,
    SegmentReport,
)
from modules.workers import (
    ChildKilled,
    MalformedReport,
    NodeTimedOut,
    NoResult,
    OutOfMemory,
    WorkerTimings,
)
from modules.workers.protocols import ChildProcess
from modules.workers.services.run_worker import RunWorker
from modules.workers.services.segment_report_file import write_report
from tests.support.builders import run as build_run
from tests.support.fakes import FakeClock

START = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"
# The context of the worker's `segment` span, which the child continues.
SEGMENT_TRACEPARENT = "00-0af7651916cd43dd8448eb211c80319c-00f067aa0ba902b7-01"
RUN = build_run(
    state=RunState.RUNNING, segment=1, pool="1c0.5m", workflow_name="wf", traceparent=TRACEPARENT
)
DELIVERY = Delivery(1, RunMessage(RUN.id), None, False)
OTHER = Delivery(2, RunMessage(RUN.id), None, False)
TIMINGS = WorkerTimings(
    heartbeat_interval_s=5.0, heartbeat_timeout_s=30.0, cancel_grace_s=5.0, poll_interval_s=1.0
)
OWNED = Heartbeat("owned", None, None)
REPORT = Finished({"ok": True})


@dataclass
class Script:
    """How the fake child and the fake operations behave in one test."""

    exit_after_s: float | None = 3.0  # None: runs until it is stopped
    exit_code: int = 0
    report: SegmentReport | None = REPORT
    obeys_term: bool = True
    claim: Run | None = RUN
    heartbeat: Callable[[datetime], Heartbeat] = lambda _now: OWNED
    complete_raises: bool = False
    keepalive_raises_at_s: float | None = None
    keepalive_error: Exception = field(default_factory=lambda: ConnectionError("lost"))
    shutdown_at_s: float | None = None
    oom_kills_after: int = 0
    dies_after_kill_s: float | None = 0.0  # None: never dies
    report_text: str | None = None  # written as the report file instead of `report`
    answer_raises: bool = False  # ack and reject fail, as on a dead connection


@dataclass
class World:
    """Everything the fakes share: the time, what was called and what was recorded."""

    script: Script
    clock: FakeClock = field(default_factory=lambda: FakeClock(START))
    calls: list[str] = field(default_factory=list[str])
    outcomes: list[SegmentOutcome] = field(default_factory=list[SegmentOutcome])
    keepalives: int = 0
    started: bool = False
    spans: list[str] = field(default_factory=list[str])
    sleep: Callable[[float], None] = lambda _s: None

    def elapsed_s(self) -> float:
        """Seconds since the test began."""
        return (self.clock.now() - START).total_seconds()


class FakeChild:
    """A child that exits on its own after a while, or when it is stopped."""

    def __init__(self, world: World) -> None:
        """Start now."""
        self._world = world
        script = world.script
        self._exit_at: float | None = (
            None if script.exit_after_s is None else world.elapsed_s() + script.exit_after_s
        )
        self._code = script.exit_code

    def poll(self) -> int | None:
        """The exit code once the exit time has come."""
        if self._exit_at is not None and self._world.elapsed_s() >= self._exit_at:
            return self._code
        return None

    def terminate(self) -> None:
        """Exit now with SIGTERM's code, unless the script says the child ignores it."""
        self._world.calls.append("terminate")
        if self._world.script.obeys_term:
            self._exit_at, self._code = self._world.elapsed_s(), -15

    def kill(self) -> None:
        """Exit now with SIGKILL's code."""
        self._world.calls.append("kill")
        after = self._world.script.dies_after_kill_s
        self._exit_at = None if after is None else self._world.elapsed_s() + after
        self._code = -9


class FakeLauncher:
    """Starts a fake child, which writes the script's report at once."""

    def __init__(self, world: World) -> None:
        """Share the world."""
        self._world = world

    def start(
        self, run_id: RunId, segment: int, pool: str, report_file: Path, traceparent: str | None
    ) -> ChildProcess:
        """Record the start and leave the report."""
        assert (run_id, segment, pool, traceparent) == (
            RUN.id,
            RUN.segment,
            RUN.pool,
            SEGMENT_TRACEPARENT,
        )
        assert report_file.parent.is_dir()
        self._world.calls.append("start")
        self._world.started = True
        if self._world.script.report_text is not None:
            report_file.write_text(self._world.script.report_text)
        elif self._world.script.report is not None:
            write_report(report_file, self._world.script.report)
        return FakeChild(self._world)


def segment_span(world: World) -> Callable[[str | None], AbstractContextManager[str | None]]:
    """A stand-in for the `segment` span: it notes when it opens and closes, and its context."""

    @contextmanager
    def scope(traceparent: str | None) -> Generator[str | None]:
        world.spans.append(f"open {traceparent}")
        try:
            yield SEGMENT_TRACEPARENT
        finally:
            world.spans.append(f"close after {world.calls[-1]}")

    return scope


class FakeConsumer:
    """Hands out the deliveries it was given, then nothing."""

    def __init__(self, world: World, deliveries: list[Delivery]) -> None:
        """Queue the deliveries."""
        self._world = world
        self._deliveries = deliveries

    def receive(self, timeout_s: float) -> Delivery | None:
        """The next delivery, or None after waiting `timeout_s` of fake time."""
        if self._deliveries:
            return self._deliveries.pop(0)
        self._world.sleep(timeout_s)
        return None

    def ack(self, delivery: Delivery) -> None:
        """Record the ack, or fail after recording it."""
        self._world.calls.append("ack")
        if self._world.script.answer_raises:
            raise BrokerUnavailable("acking")

    def reject(self, delivery: Delivery) -> None:
        """Record the reject, or fail after recording it."""
        self._world.calls.append("reject")
        if self._world.script.answer_raises:
            raise BrokerUnavailable("rejecting")

    def keepalive(self) -> None:
        """Count it, or fail once at the scripted time."""
        at = self._world.script.keepalive_raises_at_s
        if at is not None and self._world.elapsed_s() >= at:
            self._world.script.keepalive_raises_at_s = None
            raise self._world.script.keepalive_error
        self._world.keepalives += 1

    def close(self) -> None:
        """Record the close."""
        self._world.calls.append("close")


class FakeClaim:
    """Returns the scripted run."""

    def __init__(self, world: World) -> None:
        """Share the world."""
        self._world = world

    def execute(self, run_id: RunId, worker_id: str, pool: str) -> Run | None:
        """Record the claim."""
        assert (worker_id, pool) == ("w1", "1c0.5m")
        self._world.calls.append("claim")
        return self._world.script.claim


class FakeHeartbeat:
    """Answers what the script says at this time."""

    def __init__(self, world: World) -> None:
        """Share the world."""
        self._world = world

    def execute(self, run_id: RunId, segment: int) -> Heartbeat:
        """Record the beat and answer."""
        self._world.calls.append("heartbeat")
        return self._world.script.heartbeat(self._world.clock.now())


class FakeComplete:
    """Records the outcome, or fails."""

    def __init__(self, world: World) -> None:
        """Share the world."""
        self._world = world

    def execute(self, run_id: RunId, segment: int, outcome: SegmentOutcome) -> Run | None:
        """Record `complete:<outcome>`."""
        self._world.calls.append(f"complete:{type(outcome).__name__}")
        if self._world.script.complete_raises:
            raise BaseError("database gone")
        self._world.outcomes.append(outcome)
        return RUN


@dataclass
class Harness:
    """A worker on fakes, and the world they share."""

    world: World
    worker: RunWorker
    shutdown: ShutdownFlag
    health: Path

    @property
    def calls(self) -> list[str]:
        """Everything the worker did, in order."""
        return self.world.calls

    def handle(self, delivery: Delivery) -> None:
        """Handle one delivery."""
        self.worker.handle(delivery)


def make(tmp_path: Path, script: Script, deliveries: list[Delivery] | None = None) -> Harness:
    """Build a worker on fakes that follow `script`."""
    world = World(script)
    shutdown = ShutdownFlag()

    def sleep(seconds: float) -> None:
        world.clock.advance(seconds)
        at = world.script.shutdown_at_s
        if at is not None and world.elapsed_s() >= at:
            shutdown.set()

    def oom_kills() -> int:
        return world.script.oom_kills_after if world.started else 0

    world.sleep = sleep
    health = tmp_path / "health"
    worker = RunWorker(
        FakeConsumer(world, deliveries or []),
        FakeClaim(world),
        FakeHeartbeat(world),
        FakeComplete(world),
        FakeLauncher(world),
        world.clock,
        sleep,
        TIMINGS,
        "w1",
        "1c0.5m",
        shutdown,
        oom_kills,
        HealthFile(health),
        segment_span(world),
    )
    return Harness(world, worker, shutdown, health)


@pytest.fixture
def worker(tmp_path: Path) -> Harness:
    """A worker whose child finishes after three seconds with a report."""
    return make(tmp_path, Script())


def test_a_stale_message_is_acked_and_no_child_starts(tmp_path: Path) -> None:
    """A claim that fails means another worker has the run, or nobody needs it."""
    worker = make(tmp_path, Script(claim=None))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "ack"]


def test_a_normal_segment_is_recorded_and_then_acked(worker: Harness) -> None:
    """The report is recorded as it is, and the message acked only after that."""
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "complete:Finished", "ack"]
    assert worker.world.outcomes == [REPORT]
    assert structlog.contextvars.get_contextvars() == {}


def test_the_segment_runs_in_its_span_and_the_child_continues_it(worker: Harness) -> None:
    """The span continues the run's trace and closes once the outcome is recorded."""
    worker.handle(DELIVERY)
    assert worker.world.spans == [f"open {TRACEPARENT}", "close after complete:Finished"]


def test_it_heartbeats_every_interval_and_keeps_the_connection_alive_every_second(
    tmp_path: Path,
) -> None:
    """Over twelve seconds: two heartbeats, twelve keepalives and a touched health file."""
    worker = make(tmp_path, Script(exit_after_s=12.0))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "heartbeat", "heartbeat", "complete:Finished", "ack"]
    assert worker.world.keepalives == 12
    assert worker.health.exists()


def test_a_cancel_stops_the_child_with_term_then_kill_after_the_grace(tmp_path: Path) -> None:
    """A child that ignores SIGTERM is killed once the grace is over, and the cancel recorded."""
    script = Script(
        exit_after_s=None,
        obeys_term=False,
        heartbeat=lambda _now: Heartbeat("cancelling", None, None),
    )
    worker = make(tmp_path, script)
    worker.handle(DELIVERY)
    assert worker.calls == [
        "claim",
        "start",
        "heartbeat",
        "terminate",
        "kill",
        "complete:Cancelled",
        "ack",
    ]
    assert worker.world.elapsed_s() == 5.0 + 5.0


def test_after_a_kill_the_worker_waits_for_the_child_to_be_gone(tmp_path: Path) -> None:
    """The exit code is read only once the killed child has actually exited."""
    script = Script(
        exit_after_s=None,
        obeys_term=False,
        dies_after_kill_s=2.0,
        heartbeat=lambda _now: Heartbeat("lost", None, None),
    )
    worker = make(tmp_path, script)
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "heartbeat", "terminate", "kill", "ack"]
    assert worker.world.elapsed_s() == 5.0 + 5.0 + 2.0


def test_a_lost_run_stops_the_child_and_records_nothing(tmp_path: Path) -> None:
    """Another worker owns the run, so nothing is recorded; the message is still acked."""
    script = Script(exit_after_s=None, heartbeat=lambda _now: Heartbeat("lost", None, None))
    worker = make(tmp_path, script)
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "heartbeat", "terminate", "ack"]


def failing(_now: datetime) -> Heartbeat:
    """A heartbeat that cannot reach the database."""
    raise BaseError("database unreachable")


def test_heartbeats_failing_for_the_whole_timeout_count_as_lost(tmp_path: Path) -> None:
    """Thirty seconds after the last good beat (the claim) the run is given up as lost."""
    worker = make(tmp_path, Script(exit_after_s=None, heartbeat=failing))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", *["heartbeat"] * 6, "terminate", "ack"]
    assert worker.world.elapsed_s() == 30.0


def test_a_heartbeat_that_fails_for_a_while_and_recovers_carries_on(tmp_path: Path) -> None:
    """A good beat resets the count, so short outages add up to nothing."""

    def flaky(now: datetime) -> Heartbeat:
        if (now - START).total_seconds() % 30 == 0:
            return OWNED
        raise BaseError("database unreachable")

    worker = make(tmp_path, Script(exit_after_s=50.0, heartbeat=flaky))
    worker.handle(DELIVERY)
    assert worker.calls[-2:] == ["complete:Finished", "ack"]
    assert "terminate" not in worker.calls


def test_a_node_past_its_timeout_stops_the_child(tmp_path: Path) -> None:
    """A node that started at 2 s with a 7 s timeout is stopped at the beat at 10 s."""
    started = START + timedelta(seconds=2)
    script = Script(exit_after_s=None, heartbeat=lambda _now: Heartbeat("owned", started, 7.0))
    worker = make(tmp_path, script)
    worker.handle(DELIVERY)
    assert worker.calls == [
        "claim",
        "start",
        "heartbeat",
        "heartbeat",
        "terminate",
        "complete:NodeFailed",
        "ack",
    ]
    assert worker.world.outcomes == [NodeFailed(None, NodeTimedOut())]


def test_a_node_within_its_timeout_runs_on(tmp_path: Path) -> None:
    """A beat that names a running node with time left changes nothing."""
    script = Script(exit_after_s=12.0, heartbeat=lambda now: Heartbeat("owned", now, 300.0))
    worker = make(tmp_path, script)
    worker.handle(DELIVERY)
    assert worker.calls[-2:] == ["complete:Finished", "ack"]


def test_sigterm_stops_the_child_and_releases_the_run(tmp_path: Path) -> None:
    """A shutdown hands the run back without using up an attempt."""
    worker = make(tmp_path, Script(exit_after_s=None, shutdown_at_s=2.0))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "terminate", "complete:Released", "ack"]


def test_a_child_with_no_report_is_recorded_as_no_result(tmp_path: Path) -> None:
    """A child that exits without a report fails the attempt as retryable `no_result`."""
    worker = make(tmp_path, Script(report=None, exit_code=1))
    worker.handle(DELIVERY)
    assert worker.world.outcomes == [NodeFailed(None, NoResult(1))]


def test_a_child_killed_by_the_kernel_for_memory_is_out_of_memory(tmp_path: Path) -> None:
    """The OOM counter rose while the child ran, so the failure is permanent."""
    worker = make(tmp_path, Script(report=None, exit_code=-9, oom_kills_after=1))
    worker.handle(DELIVERY)
    assert worker.world.outcomes == [NodeFailed(None, OutOfMemory())]


def test_a_child_killed_some_other_way_is_killed(tmp_path: Path) -> None:
    """A signal with no OOM kill is a retryable `killed`."""
    worker = make(tmp_path, Script(report=None, exit_code=-9))
    worker.handle(DELIVERY)
    assert worker.world.outcomes == [NodeFailed(None, ChildKilled(-9))]


def test_an_error_before_the_outcome_is_recorded_rejects_the_message(tmp_path: Path) -> None:
    """The child is killed, the message goes back on the queue, and the loop goes on."""
    worker = make(tmp_path, Script(exit_after_s=None, keepalive_raises_at_s=2.0))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "kill", "reject"]
    worker.world.script.exit_after_s = 3.0
    worker.handle(OTHER)
    assert worker.calls[4:] == ["claim", "start", "complete:Finished", "ack"]
    assert structlog.contextvars.get_contextvars() == {}


def test_a_failure_to_record_the_outcome_rejects_the_message(tmp_path: Path) -> None:
    """The outcome is not in Postgres, so the message must not be acked."""
    worker = make(tmp_path, Script(complete_raises=True))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "complete:Finished", "reject"]


def test_run_forever_handles_deliveries_until_shutdown_then_closes(tmp_path: Path) -> None:
    """It handles what arrives, touches the health file while idle, and closes on shutdown."""
    worker = make(tmp_path, Script(shutdown_at_s=10.0), [DELIVERY])
    worker.worker.run_forever()
    assert worker.calls[:4] == ["claim", "start", "complete:Finished", "ack"]
    assert worker.calls[-1] == "close"
    assert worker.health.exists()


def test_a_worker_without_a_health_file_runs_too(tmp_path: Path) -> None:
    """The health file is optional."""
    harness = make(tmp_path, Script())
    world = harness.world
    worker = RunWorker(
        FakeConsumer(world, [DELIVERY]),
        FakeClaim(world),
        FakeHeartbeat(world),
        FakeComplete(world),
        FakeLauncher(world),
        world.clock,
        world.clock.advance,
        TIMINGS,
        "w1",
        "1c0.5m",
        harness.shutdown,
        lambda: 0,
        None,
        segment_span(world),
    )
    worker.handle(DELIVERY)
    assert world.calls == ["claim", "start", "complete:Finished", "ack"]
    assert not harness.health.exists()


def test_the_worker_parent_never_imports_workflow_code() -> None:
    """Importing the worker's entry point loads no `managers` package."""
    probe = (
        "import sys, apps.worker.main; "
        "sys.exit(any(m == 'managers' or m.startswith('managers.') for m in sys.modules))"
    )
    done = subprocess.run([sys.executable, "-c", probe], check=False, timeout=60)
    assert done.returncode == 0


def test_a_child_that_will_not_die_after_kill_is_given_up_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """After SIGKILL the worker waits a few seconds, logs the child it could not end, moves on."""
    script = Script(
        exit_after_s=None,
        obeys_term=False,
        dies_after_kill_s=None,
        heartbeat=lambda _now: Heartbeat("lost", None, None),
    )
    worker = make(tmp_path, script)
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "heartbeat", "terminate", "kill", "ack"]
    assert worker.world.elapsed_s() == 5.0 + 5.0 + 5.0
    assert "child_not_gone" in capsys.readouterr().out


def test_a_malformed_report_is_recorded_as_a_node_failure(tmp_path: Path) -> None:
    """A report that does not parse fails the attempt, retryable, and the message is acked."""
    worker = make(tmp_path, Script(report_text="{not json"))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "complete:NodeFailed", "ack"]
    [outcome] = worker.world.outcomes
    assert isinstance(outcome, NodeFailed)
    assert outcome.node is None
    assert isinstance(outcome.error, MalformedReport)
    assert not outcome.error.permanent


def test_the_heartbeat_timeout_counts_from_the_claims_heartbeat(tmp_path: Path) -> None:
    """A claim stamped 20 s before the segment starts leaves 10 s of failing beats, not 30."""
    claimed = replace(RUN, heartbeat_at=START - timedelta(seconds=20))
    worker = make(tmp_path, Script(claim=claimed, exit_after_s=None, heartbeat=failing))
    worker.handle(DELIVERY)
    assert worker.calls == ["claim", "start", "heartbeat", "heartbeat", "terminate", "ack"]
    assert worker.world.elapsed_s() == 10.0


def test_a_broker_lost_mid_segment_leaves_the_child_running_and_records_the_outcome(
    tmp_path: Path,
) -> None:
    """The child finishes, its outcome is recorded, and nothing is acked on the dead connection.

    The broker put the message back when the connection dropped; its redelivery finds the run
    finished and is dropped as stale. The loop then ends so the process can be restarted.
    """
    script = Script(
        exit_after_s=5.0,
        keepalive_raises_at_s=2.0,
        keepalive_error=BrokerUnavailable("connection dropped"),
    )
    worker = make(tmp_path, script, [DELIVERY, OTHER])
    with pytest.raises(BrokerUnavailable):
        worker.worker.run_forever()
    assert worker.calls == ["claim", "start", "complete:Finished", "close"]
    assert worker.world.keepalives == 1


def test_a_dead_connection_on_ack_or_reject_is_logged_and_does_not_hide_the_cause(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failing ack or reject is logged after the error that led to it, and handle returns."""
    worker = make(tmp_path, Script(answer_raises=True))
    worker.handle(DELIVERY)
    worker.world.script.complete_raises = True
    worker.handle(OTHER)
    assert worker.calls == [
        "claim",
        "start",
        "complete:Finished",
        "ack",
        "claim",
        "start",
        "complete:Finished",
        "reject",
    ]
    out = capsys.readouterr().out
    assert out.index("segment_not_recorded") < out.index("reject_failed")
    assert "ack_failed" in out
