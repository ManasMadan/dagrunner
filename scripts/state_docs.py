"""Generate `docs/state-machines.md` from the machine definitions the code runs on.

Run it with `make state-docs`. A test fails when the committed file is out of date, so the
diagrams can never drift from the code.
"""

import sys
from collections.abc import Iterable, Sequence
from enum import StrEnum
from pathlib import Path

from core.statemachine import StateMachine
from modules.runs import RUN_MACHINE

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


def _codes(states: Iterable[StrEnum]) -> str:
    """Join states as inline code, separated by commas."""
    return ", ".join(f"`{s}`" for s in states)


def render() -> str:
    """Return the whole document."""
    return "\n".join([HEADER, section("Run machine", RUN_MACHINE)])


def main(argv: Sequence[str] | None = None) -> int:
    """Write the document to the path given as the only argument, else `DEFAULT_OUTPUT`."""
    args = sys.argv[1:] if argv is None else argv
    output = Path(args[0]) if args else DEFAULT_OUTPUT
    output.write_text(render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
