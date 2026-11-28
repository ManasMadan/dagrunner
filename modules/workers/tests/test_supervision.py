"""The supervision machine, the outcome table and the OOM counter."""

from pathlib import Path

import pytest

from core.errors import BaseError
from core.statemachine import InvalidTransition
from modules.runs import Cancelled, Finished, NodeFailed, Paused, Released, SegmentOutcome, Stopped
from modules.runs.dto.segment_outcome_dto import SegmentReport
from modules.workers import (
    SUPERVISION_MACHINE,
    ChildExit,
    ChildKilled,
    NodeTimedOut,
    NoResult,
    OutOfMemory,
    StopReason,
    SupervisionEvent,
    SupervisionState,
    decide_outcome,
)
from modules.workers.services.read_oom_kills import read_oom_kills

ERR = BaseError("boom", type="RuntimeError", node="b")
REPORT = Finished({"ok": True})
CLEAN, KILLED, OOM = ChildExit(0, False), ChildExit(-9, False), ChildExit(-9, True)

St = SupervisionState
Ev = SupervisionEvent


@pytest.mark.parametrize(
    ("reason", "report", "exit", "outcome"),
    [
        (None, REPORT, CLEAN, REPORT),
        (None, Paused("gate", {}, "i-1"), CLEAN, Paused("gate", {}, "i-1")),
        (None, Stopped(("b",)), CLEAN, Stopped(("b",))),
        (None, NodeFailed("b", ERR), CLEAN, NodeFailed("b", ERR)),
        (None, None, ChildExit(1, False), NodeFailed(None, NoResult(1))),
        (None, None, OOM, NodeFailed(None, OutOfMemory())),
        (None, None, KILLED, NodeFailed(None, ChildKilled(-9))),
        (StopReason.TIMEOUT, None, KILLED, NodeFailed(None, NodeTimedOut())),
        (StopReason.CANCEL, REPORT, CLEAN, Cancelled()),
        (StopReason.LOST, REPORT, CLEAN, None),
        (StopReason.SHUTDOWN, None, KILLED, Released()),
        (StopReason.SHUTDOWN, REPORT, CLEAN, Released()),
        (StopReason.SHUTDOWN, Paused("gate", {}, "i-1"), CLEAN, Paused("gate", {}, "i-1")),
        (StopReason.TIMEOUT, Paused("gate", {}, "i-1"), CLEAN, Paused("gate", {}, "i-1")),
        (StopReason.CANCEL, Paused("gate", {}, "i-1"), CLEAN, Cancelled()),
        (StopReason.LOST, Paused("gate", {}, "i-1"), CLEAN, None),
    ],
)
def test_decide_outcome(
    reason: StopReason | None,
    report: SegmentReport | None,
    exit: ChildExit,
    outcome: SegmentOutcome | None,
) -> None:
    """A stop reason wins, then the child's report, then how the child died."""
    assert decide_outcome(reason, report, exit) == outcome


def test_the_failures_the_worker_adds_are_retryable_except_out_of_memory() -> None:
    """Only memory is permanent: the same node would need the same memory again."""
    assert [e.permanent for e in (NoResult(1), ChildKilled(-9), NodeTimedOut())] == [False] * 3
    assert OutOfMemory().permanent
    assert [e.type for e in (NoResult(1), OutOfMemory(), ChildKilled(-9), NodeTimedOut())] == [
        "no_result",
        "out_of_memory",
        "killed",
        "timeout",
    ]


def test_supervision_machine() -> None:
    """The four transitions and nothing else."""
    machine = SUPERVISION_MACHINE
    assert machine.initial is St.STARTING
    moves = {
        (event, state): machine.target(event, state)
        for event in Ev
        for state in St
        if machine.can_fire(event, state)
    }
    assert moves == {
        (Ev.CHILD_STARTED, St.STARTING): St.RUNNING,
        (Ev.CHILD_EXITED, St.RUNNING): St.DONE,
        (Ev.STOP, St.RUNNING): St.STOPPING,
        (Ev.CHILD_STOPPED, St.STOPPING): St.DONE,
    }
    assert machine.final_states == frozenset({St.DONE})
    with pytest.raises(InvalidTransition):
        machine.target(Ev.CHILD_EXITED, St.STOPPING)


def test_read_oom_kills(tmp_path: Path) -> None:
    """The `oom_kill` line of memory.events is read; a missing file reads 0."""
    events = tmp_path / "memory.events"
    events.write_text("low 0\nhigh 0\nmax 2\noom 4\noom_kill 3\noom_group_kill 0\n")
    assert read_oom_kills(events) == 3
    assert read_oom_kills(tmp_path / "missing") == 0


def test_a_memory_events_file_with_no_oom_kill_line_reads_zero(tmp_path: Path) -> None:
    """A kernel that does not count OOM kills has none to report."""
    events = tmp_path / "memory.events"
    events.write_text("low 0\nhigh 0\n")
    assert read_oom_kills(events) == 0
