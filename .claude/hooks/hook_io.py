"""What every Claude Code hook here shares: reading the event, answering, running tools.

Claude Code sends a hook its event as JSON on stdin. A hook answers with an exit code
(0 to carry on, 2 to block and send stderr back to Claude) or with JSON on stdout. Input
a hook cannot read is reported with exit 1, which Claude Code shows without blocking.
"""

import json
import logging
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Literal, TextIO

type Decision = Literal["allow", "ask", "deny"]
# The file the Claude Code hooks and the git pre-commit hook both run to find suppressions.
CHECK_SUPPRESSIONS = Path(__file__).resolve().parents[2] / "scripts" / "check_suppressions.py"


# No handler is configured, so records go to stderr through logging's last-resort handler,
# which is where Claude Code reads a hook's message.
logger = logging.getLogger(__name__)


class HookInputError(Exception):
    """The event on stdin is not what the hook expects."""


class JsonObject(dict[str, object]):
    """A JSON object as parsed here, so a type check can tell it from other values."""


def read_event(stream: TextIO | None = None) -> JsonObject:
    """Parses the event Claude Code sends on stdin."""
    try:
        event: object = json.load(stream or sys.stdin, object_pairs_hook=JsonObject)
    except json.JSONDecodeError as error:
        raise HookInputError(f"the event is not JSON: {error}") from error
    if not isinstance(event, JsonObject):
        raise HookInputError("the event is not a JSON object")
    return event


def field(event: JsonObject, *path: str) -> object:
    """The value at a path of keys, or None where the path stops."""
    value: object = event
    for key in path:
        if not isinstance(value, JsonObject):
            return None
        value = value.get(key)
    return value


def text_field(event: JsonObject, *path: str) -> str:
    """A string the event must carry."""
    value = field(event, *path)
    if not isinstance(value, str):
        raise HookInputError(f"the event has no text at {'.'.join(path)}")
    return value


def project_dir() -> Path:
    """The project root Claude Code passes to every hook."""
    value = os.environ.get("CLAUDE_PROJECT_DIR")
    if not value:
        raise HookInputError("CLAUDE_PROJECT_DIR is not set")
    return Path(value)


def project_path(path: str, root: Path, cwd: Path) -> str | None:
    """A path as the repo names it (`core/clock.py`, `.` for the root), or None outside."""
    absolute = os.path.normpath(os.path.join(cwd, path))
    relative = os.path.relpath(absolute, root)
    if relative.startswith(".."):
        return None
    return Path(relative).as_posix()


def executable(name: str) -> str:
    """The full path of a tool on PATH; a missing tool is an error, not a skipped check."""
    path = shutil.which(name)
    if path is None:
        raise FileNotFoundError(f"{name} is not on PATH")
    return path


def permission(decision: Decision, reason: str, out: TextIO | None = None) -> None:
    """Answers a PreToolUse event. "allow" prints nothing, so the usual permission rules apply."""
    if decision == "allow":
        return
    answer = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }
    }
    (out or sys.stdout).write(json.dumps(answer) + "\n")


def run(handler: Callable[[JsonObject], int]) -> int:
    """Reads the event and hands it to the hook; input it cannot read exits 1.

    For the hooks that tidy up after an edit or a turn: when one cannot run, the user is
    told and the work carries on.
    """
    try:
        return handler(read_event())
    except HookInputError as error:
        sys.stderr.write(f"{Path(sys.argv[0]).name}: {error}\n")
        return 1


def run_guard(handler: Callable[[JsonObject], int]) -> int:
    """Like `run`, but for a guard: any failure blocks the call (exit 2) and says why.

    A guard that cannot decide must not let the call through, so every error counts,
    not only unreadable input.
    """
    try:
        return handler(read_event())
    except Exception:
        logger.exception("The guard could not decide, so the call is blocked")
        return 2
