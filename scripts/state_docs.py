"""Generate `docs/state-machines.md` from the machine definitions the code runs on.

Run it with `make state-docs`. A test fails when the committed file is out of date, so the
diagrams can never drift from the code.
"""

import sys
from collections.abc import Iterable, Sequence
from enum import StrEnum
from pathlib import Path

from core.errors import BaseError
from core.statemachine import StateMachine
from modules.runs import (
    RUN_MACHINE,
    Finished,
    NodeFailed,
    Paused,
    SegmentOutcome,
    SegmentReport,
    Stopped,
)
from modules.workers import SUPERVISION_MACHINE, ChildExit, StopReason, decide_outcome

DEFAULT_OUTPUT = Path("docs/state-machines.md")

HEADER = """\
# State machines

I generate this file from the machine definitions with `make state-docs`; I don't edit it by
hand. Each machine lists its events, the states each one may fire from and the state it leads
to. An event fired from any other state raises `InvalidTransition`.
"""


def section[S: StrEnum, E: StrEnum](title: str, machine: StateMachine[S, E]) -> str:
    """Render one machine: its events as a table, then its Mermaid diagram."""
    rows = [
        f"| `{t.event}` | {_codes(machine.in_order(t.sources))} | `{t.target}` |"
        for t in machine.transitions
    ]
    final = _codes(machine.in_order(machine.final_states))
    return "\n".join(
        [
            f"## {title}",
            "",
            f"It starts in `{machine.initial}`. Final states: {final}.",
            "",
            "| Event | From | To |",
            "|---|---|---|",
            *rows,
            "",
            "```mermaid",
            machine.to_mermaid().rstrip("\n"),
            "```",
            "",
        ]
    )


_CLEAN = ChildExit(0, oom_killed=False)
_FAILED = NodeFailed("b", BaseError("boom"))
# How a segment can end, with what the worker knows when it does. The table below is what
# `decide_outcome` returns for each, so the doc shows the rule the worker runs.
OUTCOME_CASES: tuple[tuple[str, StopReason | None, SegmentReport | None, ChildExit], ...] = (
    ("The child reported the graph finished", None, Finished({}), _CLEAN),
    ("The child reported a pause for approval", None, Paused("gate", {}, "i-1"), _CLEAN),
    (
        "The child reported a stop before another pool's or a limited node",
        None,
        Stopped(("b",)),
        _CLEAN,
    ),
    ("The child reported a node failure", None, _FAILED, _CLEAN),
    ("The child exited with no report", None, None, ChildExit(1, oom_killed=False)),
    ("The kernel killed the child for memory", None, None, ChildExit(-9, oom_killed=True)),
    ("The child was killed some other way", None, None, ChildExit(-9, oom_killed=False)),
    ("Stopped for `timeout`", StopReason.TIMEOUT, None, ChildExit(-15, oom_killed=False)),
    ("Stopped for `cancel`", StopReason.CANCEL, None, ChildExit(-15, oom_killed=False)),
    ("Stopped for `lost`", StopReason.LOST, None, ChildExit(-15, oom_killed=False)),
    ("Stopped for `shutdown`", StopReason.SHUTDOWN, None, ChildExit(-15, oom_killed=False)),
    (
        "Stopped for `shutdown` or `timeout` after the child reported a pause",
        StopReason.SHUTDOWN,
        Paused("gate", {}, "i-1"),
        _CLEAN,
    ),
)


def outcome_table() -> str:
    """Render the supervision machine's outcome table from `decide_outcome` itself."""
    rows = [
        f"| {label} | {_describe(decide_outcome(reason, report, exit))} |"
        for label, reason, report, exit in OUTCOME_CASES
    ]
    return "\n".join(
        [
            "### What is recorded for the run",
            "",
            "A stop reason wins over a report, except that a pause the child reported wins over a"
            " shutdown or a timeout; a report wins over how the child exited.",
            "",
            "| How the segment ended | Recorded as |",
            "|---|---|",
            *rows,
            "",
        ]
    )


def _describe(outcome: SegmentOutcome | None) -> str:
    """Name an outcome; a failure the worker adds names its error and whether it is permanent."""
    if outcome is None:
        return "nothing; another worker owns the run"
    if outcome == _FAILED:
        return "the child's `NodeFailed`, as it reported it"
    if isinstance(outcome, NodeFailed):
        kind = "permanent" if outcome.error.permanent else "retryable"
        return f"`NodeFailed`, {kind} `{outcome.error.type}`"
    return f"`{type(outcome).__name__}`"


def _codes(states: Iterable[StrEnum]) -> str:
    """Join states as inline code, separated by commas."""
    return ", ".join(f"`{s}`" for s in states)


def render() -> str:
    """Return the whole document."""
    return "\n".join(
        [
            HEADER,
            section("Run machine", RUN_MACHINE),
            section("Worker supervision machine", SUPERVISION_MACHINE),
            outcome_table(),
        ]
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Write the document to the path given as the only argument, else `DEFAULT_OUTPUT`."""
    args = sys.argv[1:] if argv is None else argv
    output = Path(args[0]) if args else DEFAULT_OUTPUT
    output.write_text(render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
