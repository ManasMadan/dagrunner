"""Tests for the end-of-turn checks."""

import io
import json
from pathlib import Path

import pytest

import verify_turn
from conftest import Git


def stop(root: Path, monkeypatch: pytest.MonkeyPatch, *, active: bool = False) -> int:
    """Runs the hook for a turn ending in `root`."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    event = {"hook_event_name": "Stop", "stop_hook_active": active}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    return verify_turn.main()


def test_verify_turn_passes_when_nothing_changed(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clean tree, or one with only non-Python changes, has nothing to check."""
    assert stop(git_repo, monkeypatch) == 0
    (git_repo / "notes.md").write_text("x\n")
    assert stop(git_repo, monkeypatch) == 0


def test_verify_turn_sends_failures_back(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A changed file that fails a check blocks the stop with the failing output."""
    (git_repo / "bad.py").write_text("x = y\n")
    assert stop(git_repo, monkeypatch) == 2
    err = capsys.readouterr().err
    assert "## ruff check" in err
    assert "F821" in err


def test_verify_turn_runs_the_tests_beside_a_changed_file(
    git_repo: Path, git: Git, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The unit tests next to a changed module run, and their failure is sent back."""
    package = git_repo / "pkg"
    (package / "tests").mkdir(parents=True)
    (package / "mod.py").write_text('"""A module."""\n\nVALUE = 1\n')
    (package / "tests" / "test_mod.py").write_text(
        '"""Tests."""\n\n\ndef test_value() -> None:\n    """It fails."""\n    assert 1 == 2\n'
    )
    assert stop(git_repo, monkeypatch) == 2
    assert "## unit tests" in capsys.readouterr().err
    git("add", ".")
    git("commit", "--quiet", "-m", "test(tests): add pkg")
    git("mv", "pkg/mod.py", "pkg/renamed.py")
    (package / "tests" / "test_mod.py").unlink()
    (package / "tests" / "helpers.py").write_text('"""No tests here."""\n')
    assert stop(git_repo, monkeypatch) == 0


def test_verify_turn_does_nothing_when_it_already_sent_the_turn_back(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When this stop follows one of ours, the turn ends even though checks would fail."""
    (git_repo / "bad.py").write_text("x = y\n")
    assert stop(git_repo, monkeypatch, active=True) == 0


def test_unit_test_folders(tmp_path: Path) -> None:
    """A file in a tests folder maps to it; another file maps to the nearest one above it."""
    (tmp_path / "a" / "tests").mkdir(parents=True)
    (tmp_path / "c" / "tests").mkdir(parents=True)
    files = ["a/tests/sub/test_x.py", "a/mod.py", "b/mod.py", "c/services/deep/x.py"]
    assert verify_turn.unit_test_paths(files, tmp_path) == ["a/tests", "c/tests"]


def test_a_change_under_core_modules_or_apps_also_runs_the_conventions_test(
    tmp_path: Path,
) -> None:
    """The layout rules cover every file there, so a change to one runs their test too."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_conventions.py").write_text("")
    for folder in ("scripts", "core", "modules/runs"):
        (tmp_path / folder / "tests").mkdir(parents=True)
    assert verify_turn.unit_test_paths(["scripts/x.py"], tmp_path) == ["scripts/tests"]
    assert verify_turn.unit_test_paths(["core/clock.py", "modules/runs/dto/d.py"], tmp_path) == [
        "core/tests",
        "modules/runs/tests",
        "tests/test_conventions.py",
    ]


def test_only_the_unit_tests_may_find_nothing_to_run(tmp_path: Path) -> None:
    """pytest's exit 5 (no tests collected) passes; every other check must exit 0."""
    (tmp_path / "a" / "tests").mkdir(parents=True)
    checks = {check.name: check.passing for check in verify_turn.checks_for(["a/m.py"], tmp_path)}
    assert checks == {
        "ruff check": frozenset({0}),
        "ruff format": frozenset({0}),
        "basedpyright": frozenset({0}),
        "unit tests": frozenset({0, 5}),
    }
