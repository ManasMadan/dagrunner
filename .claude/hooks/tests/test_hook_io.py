"""Tests for what the hooks share."""

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest

import bash_guard
import format_file
import guard_files
import statusline
import verify_turn
from hook_io import (
    HookInputError,
    JsonObject,
    executable,
    field,
    permission,
    project_dir,
    project_path,
    read_event,
    text_field,
)

# The guards fail closed (exit 2 blocks the call); the others report and carry on (exit 1).
HOOK_MAINS: list[tuple[Callable[[], int], int]] = [
    (bash_guard.main, 2),
    (guard_files.main, 2),
    (format_file.main, 1),
    (statusline.main, 1),
    (verify_turn.main, 1),
]


@pytest.mark.parametrize(("main", "code"), HOOK_MAINS)
@pytest.mark.parametrize("stdin", ["not json", "[1, 2]", "{}"])
def test_a_hook_given_input_it_cannot_read_reports_it(
    main: Callable[[], int],
    code: int,
    stdin: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unreadable input, or an event without what the hook needs, is reported, not swallowed."""
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    assert main() == code
    assert (capsys.readouterr().err + caplog.text).strip()


def test_read_event_parses_nested_objects() -> None:
    """Objects at every depth come back as JsonObject, so fields can be looked up."""
    event = read_event(io.StringIO(json.dumps({"tool_input": {"command": "ls"}, "n": 1})))
    assert text_field(event, "tool_input", "command") == "ls"
    assert field(event, "n") == 1
    assert field(event, "n", "deeper") is None
    assert field(event, "missing") is None


def test_text_field_requires_text() -> None:
    """A missing or non-text value is an input error naming the path."""
    with pytest.raises(HookInputError, match=r"tool_input\.command"):
        text_field(JsonObject(tool_input=JsonObject(command=3)), "tool_input", "command")


def test_project_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The root comes from CLAUDE_PROJECT_DIR, which must be set."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert project_dir() == tmp_path
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "")
    with pytest.raises(HookInputError):
        project_dir()


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/repo/core/clock.py", "core/clock.py"),
        ("core/clock.py", "core/clock.py"),
        ("./uv.lock", "uv.lock"),
        ("../repo/.env", ".env"),
        ("/repo", "."),
        ("/elsewhere/uv.lock", None),
        ("/repo/../uv.lock", None),
    ],
)
def test_project_path(path: str, expected: str | None) -> None:
    """Paths are named as the repo names them; anything outside it is None."""
    assert project_path(path, Path("/repo"), Path("/repo")) == expected


def test_permission_prints_nothing_for_allow() -> None:
    """Allow leaves the decision to the usual permission rules."""
    out = io.StringIO()
    permission("allow", "", out)
    assert out.getvalue() == ""


def test_permission_answers_deny_and_ask() -> None:
    """Deny and ask are PreToolUse answers with the reason."""
    out = io.StringIO()
    permission("ask", "check this", out)
    answer = json.loads(out.getvalue())["hookSpecificOutput"]
    assert answer == {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": "check this",
    }


def test_a_missing_tool_is_an_error() -> None:
    """A tool that is not on PATH raises instead of being skipped."""
    with pytest.raises(FileNotFoundError, match="not on PATH"):
        executable("no-such-tool-anywhere")
