"""Tests for the status line."""

import io
import json
from pathlib import Path

import pytest

import statusline
from conftest import Git


def test_statusline_prints_branch_changed_files_and_model(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Project name, branch, number of changed files and the model."""
    (git_repo / "a.py").write_text("x = 1\n")
    (git_repo / "b.py").write_text("x = 1\n")
    event = {"workspace": {"project_dir": str(git_repo)}, "model": {"display_name": "Opus"}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    assert statusline.main() == 0
    assert capsys.readouterr().out == "dagrunner · main · 2 changed · Opus\n"


def test_a_detached_head_says_so(git_repo: Path, git: Git) -> None:
    """With no branch checked out the line says detached."""
    git("checkout", "--quiet", "--detach")
    assert statusline.status_line(git_repo, "Opus") == "dagrunner · detached · 0 changed · Opus"
