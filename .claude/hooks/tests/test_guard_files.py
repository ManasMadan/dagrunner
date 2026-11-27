"""Tests for the edit guard."""

import io
import json
from pathlib import Path

import pytest

import guard_files
from conftest import Git


@pytest.mark.parametrize(
    ("path", "decision"),
    [
        ("uv.lock", "deny"),
        (".env", "deny"),
        (".env.local", "deny"),
        ("migrations/versions/0001_initial.py", "deny"),
        ("migrations/versions/0002_new.py", "allow"),
        (".claude/settings.json", "ask"),
        (".claude/hooks/guard_files.py", "ask"),
        (".githooks/pre-commit", "ask"),
        ("pyproject.toml", "ask"),
        ("CLAUDE.md", "ask"),
        ("core/clock.py", "allow"),
        (".env.example", "allow"),
        (".claude", "ask"),
        (".githooks", "ask"),
        ("migrations/versions", "deny"),
        ("migrations", "deny"),
        (".", "deny"),
        ("UV.LOCK", "deny"),
        (".ENV", "deny"),
        (".Env.Local", "deny"),
        (".ENV.EXAMPLE", "allow"),
        (".Claude/settings.json", "ask"),
        ("PyProject.toml", "ask"),
        ("Migrations/Versions/0001_initial.py", "deny"),
        ("core", "allow"),
    ],
)
def test_guard_files(path: str, decision: str) -> None:
    """Refused, asked about or allowed, by path."""
    assert guard_files.decide(path, tracked={"migrations/versions/0001_initial.py"}) == decision


def answer(
    event: dict[str, object],
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> str:
    """Runs the hook on one event and returns the decision it printed, or "allow"."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    assert guard_files.main() == 0
    out = capsys.readouterr().out
    if not out:
        return "allow"
    decision: object = json.loads(out)["hookSpecificOutput"]["permissionDecision"]
    assert isinstance(decision, str)
    return decision


def test_main_fails_closed_when_it_cannot_decide(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Unreadable input blocks the edit (exit 2) and says why."""
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    assert guard_files.main() == 2
    assert "not JSON" in caplog.text  # logged with its traceback, which reaches stderr


def test_main_reads_tracked_migrations_from_git(
    git_repo: Path, git: Git, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A migration counts as applied once git tracks it."""
    migration = git_repo / "migrations" / "versions" / "0001_initial.py"
    migration.parent.mkdir(parents=True)
    migration.write_text("x = 1\n")
    event = {"tool_input": {"file_path": str(migration)}}
    assert answer(event, git_repo, monkeypatch, capsys) == "allow"
    git("add", ".")
    assert answer(event, git_repo, monkeypatch, capsys) == "deny"


def test_main_handles_notebooks_and_files_outside_the_repo(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A notebook path is judged like a file path; a file outside the repo is not ours."""
    notebook = {"tool_input": {"notebook_path": str(git_repo / ".claude" / "x.ipynb")}}
    assert answer(notebook, git_repo, monkeypatch, capsys) == "ask"
    outside = {"tool_input": {"file_path": "/somewhere/else/uv.lock"}}
    assert answer(outside, git_repo, monkeypatch, capsys) == "allow"
