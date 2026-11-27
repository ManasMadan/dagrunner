"""The worker loop: take a run off the pool's queue, run one segment of it, record how it ended."""

import signal
import tempfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from pathlib import Path

from core.broker import BrokerUnavailable, Consumer, Delivery
from core.clock import Clock
from core.logging import bind_context, setup_logger, unbind_context
from core.process import HealthFile, ShutdownFlag
from modules.runs import Heartbeat, NodeFailed, Run, SegmentReport
from modules.workers.dto.child_exit_dto import ChildExit
from modules.workers.dto.worker_timings_dto import WorkerTimings
from modules.workers.enums.stop_reason import StopReason
from modules.workers.enums.supervision_event import SupervisionEvent
from modules.workers.enums.supervision_state import SupervisionState
from modules.workers.errors.malformed_report_error import MalformedReport
from modules.workers.machines.supervision_machine import SUPERVISION_MACHINE
from modules.workers.protocols.child_launcher_protocol import ChildLauncher
from modules.workers.protocols.child_process_protocol import ChildProcess
from modules.workers.protocols.claim_operation_protocol import ClaimOperation
from modules.workers.protocols.complete_operation_protocol import CompleteOperation
from modules.workers.protocols.heartbeat_operation_protocol import HeartbeatOperation
from modules.workers.services.decide_outcome import decide_outcome
from modules.workers.services.segment_report_file import read_report

logger = setup_logger(__name__)

RECEIVE_TIMEOUT_S = 1.0
# The fields bound to the log context for the length of one message.
_RUN_FIELDS = ("run_id", "tenant_id", "workflow", "segment")
# What a heartbeat says about the run, as the reason to stop the child; None is carry on.
_STOP_FOR: dict[str, StopReason | None] = {
    "owned": None,
    "cancelling": StopReason.CANCEL,
    "lost": StopReason.LOST,
}


class _Watch:
    """What the worker knows about the segment between heartbeats.

    `last_beat_at` is when the run was last known to be ours (the claim, then each good
    heartbeat); heartbeats failing for the heartbeat timeout after it mean the run is lost.
    `last_try_at` is when a heartbeat was last tried, good or not; the next is one interval on.
    `broker_error` is the error that ended the broker connection during the segment, if one
    did: the child is left to finish, keepalives stop, and the message is not answered.
    """

    def __init__(self, beat_at: datetime, started_at: datetime) -> None:
        """Start from the claim's heartbeat; the first heartbeat is one interval after the start."""
        self.last_beat_at = beat_at
        self.last_try_at = started_at
        self.broker_error: BrokerUnavailable | None = None


class RunWorker:
    """Supervises one segment at a time for its pool (spec section 12).

    The child process runs the graph; this parent records the outcome, so a broken workflow
    can never take the loop down. Supervising a segment walks the supervision machine:
    `child_started`, then either `child_exited` or `stop` and `child_stopped`. How the segment
    ended is looked up in the outcome table (`decide_outcome`), and the message is acked only
    after the outcome is in Postgres.
    """

    def __init__(
        self,
        consumer: Consumer,
        claim: ClaimOperation,
        heartbeat: HeartbeatOperation,
        complete: CompleteOperation,
        launcher: ChildLauncher,
        clock: Clock,
        sleep: Callable[[float], None],
        timings: WorkerTimings,
        worker_id: str,
        pool: str,
        shutdown: ShutdownFlag,
        oom_kills: Callable[[], int],
        health: HealthFile | None,
        segment_span: Callable[[str | None], AbstractContextManager[str | None]],
    ) -> None:
        """Keep the collaborators; nothing starts until `run_forever` or `handle`.

        `segment_span(run.traceparent)` wraps each segment, from the child's start to the
        recorded outcome, and yields the trace context the child continues. The worker's app
        wires telemetry's `span_in_trace` here, so this loop never imports telemetry.
        """
        self._consumer = consumer
        self._claim = claim
        self._heartbeat = heartbeat
        self._complete = complete
        self._launcher = launcher
        self._clock = clock
        self._sleep = sleep
        self._timings = timings
        self._worker_id = worker_id
        self._pool = pool
        self._shutdown = shutdown
        self._oom_kills = oom_kills
        self._health = health
        self._segment_span = segment_span

    def run_forever(self) -> None:
        """Handle deliveries until a shutdown is asked for, then close the consumer.

        A broker connection lost during a segment ends the loop by raising, after the consumer
        is closed, so the process exits and is restarted with a fresh connection.
        """
        try:
            while not self._shutdown.is_set():
                self._touch_health()
                delivery = self._consumer.receive(RECEIVE_TIMEOUT_S)
                if delivery is not None:
                    self.handle(delivery)
        finally:
            self._answer(self._consumer.close, "close_failed")

    def handle(self, delivery: Delivery) -> None:
        """Claim the run, supervise its segment, record the outcome, then ack.

        A stale message is acked and dropped. Any error before the outcome is recorded is
        logged and the message rejected, which puts it back on the queue and counts toward
        its delivery limit; the loop goes on with the next one. If the broker connection died
        during the segment, the outcome is still recorded but nothing is acked: the broker has
        already put the message back, and its redelivery is dropped as stale. Then the broker
        error is raised.
        """
        run_id = str(delivery.message.run_id)
        try:
            broker_error = self._claim_and_run(delivery)
        except Exception:
            logger.exception("segment_not_recorded", run_id=run_id)
            self._answer(lambda: self._consumer.reject(delivery), "reject_failed")
            return
        finally:
            unbind_context(*_RUN_FIELDS)
        if broker_error is not None:
            logger.error("broker_lost_during_segment", run_id=run_id)
            raise broker_error
        self._answer(lambda: self._consumer.ack(delivery), "ack_failed")

    def _claim_and_run(self, delivery: Delivery) -> BrokerUnavailable | None:
        """Claim the run and run its segment; return the broker error the segment met, if any."""
        run = self._claim.execute(delivery.message.run_id, self._worker_id, self._pool)
        return None if run is None else self._run_segment(run)

    def _run_segment(self, run: Run) -> BrokerUnavailable | None:
        """Run the segment inside its span, with the run's fields on every log line."""
        bind_context(
            run_id=str(run.id),
            tenant_id=str(run.tenant_id),
            workflow=run.workflow_name,
            segment=run.segment,
        )
        with self._segment_span(run.traceparent) as traceparent:
            return self._supervise_and_record(run, traceparent)

    def _supervise_and_record(self, run: Run, traceparent: str | None) -> BrokerUnavailable | None:
        """Start the child in `traceparent`'s trace, supervise it and record what the table says."""
        now = self._clock.now()
        # The claim stamped the heartbeat; a run can be given up as lost counting from then.
        watch = _Watch(now if run.heartbeat_at is None else run.heartbeat_at, now)
        with tempfile.TemporaryDirectory(prefix="segment-") as folder:
            report_file = Path(folder) / "report.json"
            kills_before = self._oom_kills()
            child = self._launcher.start(run.id, run.segment, self._pool, report_file, traceparent)
            try:
                reason, returncode = self._supervise(run, child, watch)
            except Exception:
                child.kill()
                raise
            exit = ChildExit(returncode, self._oom_kills() > kills_before)
            outcome = decide_outcome(reason, _read(report_file), exit)
        # The outcome's name only: a result or an approval payload can be large and is not a log's.
        logger.info(
            "segment_ended",
            reason=reason,
            returncode=returncode,
            outcome=type(outcome).__name__,
            error=outcome.error.type if isinstance(outcome, NodeFailed) else None,
        )
        if outcome is not None:
            self._complete.execute(run.id, run.segment, outcome)
        return watch.broker_error

    def _supervise(
        self, run: Run, child: ChildProcess, watch: _Watch
    ) -> tuple[StopReason | None, int]:
        """Walk the supervision machine until `done`; return the stop reason and the exit code."""
        state = self._fire(SupervisionEvent.CHILD_STARTED, SUPERVISION_MACHINE.initial)
        while True:
            self._pause(watch)
            returncode = child.poll()
            if returncode is not None:
                self._fire(SupervisionEvent.CHILD_EXITED, state)
                return None, returncode
            reason = self._reason_to_stop(run, watch)
            if reason is not None:
                state = self._fire(SupervisionEvent.STOP, state)
                logger.info("stopping_child", reason=reason)
                returncode = self._stop(child, watch)
                self._fire(SupervisionEvent.CHILD_STOPPED, state)
                return reason, returncode

    def _reason_to_stop(self, run: Run, watch: _Watch) -> StopReason | None:
        """Say why the child must stop now, if it must: a shutdown, or what a heartbeat says."""
        if self._shutdown.is_set():
            return StopReason.SHUTDOWN
        now = self._clock.now()
        if now < watch.last_try_at + timedelta(seconds=self._timings.heartbeat_interval_s):
            return None
        watch.last_try_at = now
        try:
            beat = self._heartbeat.execute(run.id, run.segment)
        except Exception:
            logger.exception("heartbeat_failed")
            failing_s = (now - watch.last_beat_at).total_seconds()
            return StopReason.LOST if failing_s >= self._timings.heartbeat_timeout_s else None
        watch.last_beat_at = now
        return _STOP_FOR[beat.status] or _timed_out(beat, now)

    def _stop(self, child: ChildProcess, watch: _Watch) -> int:
        """SIGTERM the child's group, give it the grace period, then SIGKILL; return its code.

        A child still there a few seconds after SIGKILL (stuck in the kernel) is logged and
        given up on as killed, so one unkillable process cannot stop the worker for good.
        """
        child.terminate()
        returncode = self._wait(child, self._timings.cancel_grace_s, watch)
        if returncode is not None:
            return returncode
        child.kill()
        returncode = self._wait(child, self._timings.kill_wait_s, watch)
        if returncode is not None:
            return returncode
        logger.error("child_not_gone", wait_s=self._timings.kill_wait_s)
        return -signal.SIGKILL

    def _wait(self, child: ChildProcess, limit_s: float, watch: _Watch) -> int | None:
        """Poll the child for up to `limit_s`; its exit code, or None if it is still running."""
        deadline = self._clock.now() + timedelta(seconds=limit_s)
        while (returncode := child.poll()) is None and self._clock.now() < deadline:
            self._pause(watch)
        return returncode

    def _pause(self, watch: _Watch) -> None:
        """Wait one poll interval, then service the connection and touch the health file.

        Once the connection is lost the child is left to finish: keepalives stop and the
        segment's outcome is still recorded.
        """
        self._sleep(self._timings.poll_interval_s)
        if watch.broker_error is None:
            try:
                self._consumer.keepalive()
            except BrokerUnavailable as exc:
                logger.exception("broker_lost")
                watch.broker_error = exc
        self._touch_health()

    @staticmethod
    def _answer(action: Callable[[], None], failed_event: str) -> None:
        """Ack, reject or close; a failure is logged, never raised over what led here."""
        try:
            action()
        except Exception:
            logger.exception(failed_event)

    def _touch_health(self) -> None:
        """Show the process is alive, when it has a health file."""
        if self._health is not None:
            self._health.touch()

    @staticmethod
    def _fire(event: SupervisionEvent, state: SupervisionState) -> SupervisionState:
        """Move the supervision machine; an event not permitted here raises."""
        return SUPERVISION_MACHINE.target(event, state)


def _timed_out(beat: Heartbeat, now: datetime) -> StopReason | None:
    """Say `timeout` when the nodes now running have passed the shortest of their timeouts.

    It is judged right after a heartbeat, on what that heartbeat said, so a node that has
    already finished is never stopped on stale news.
    """
    if beat.step_started_at is None or beat.node_timeout_s is None:
        return None
    if now >= beat.step_started_at + timedelta(seconds=beat.node_timeout_s):
        return StopReason.TIMEOUT
    return None


def _read(report_file: Path) -> SegmentReport | None:
    """Read the child's report; one that does not parse is a retryable failure of the segment."""
    try:
        return read_report(report_file)
    except MalformedReport as exc:
        logger.warning("malformed_report", error=exc.message)
        return NodeFailed(None, exc)
