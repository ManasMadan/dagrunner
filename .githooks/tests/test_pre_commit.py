"""Tests for the pre-commit hook and the two launchers git runs."""

import subprocess
from pathlib import Path

import pytest

import pre_commit
from conftest import Git

HOOKS = Path(__file__).resolve().parents[1]


@pytest.fixture
def in_repo(git_repo: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Runs the test from inside the repository, where git runs its hooks."""
    monkeypatch.chdir(git_repo)
    return git_repo


def test_nothing_staged_passes(in_repo: Path) -> None:
    """With no staged Python file there is nothing to check."""
    (in_repo / "notes.txt").write_text("x=1\n")
    assert pre_commit.main() == 0


def test_pre_commit_formats_lints_and_restages(in_repo: Path, git: Git) -> None:
    """A badly formatted staged file is formatted, and the formatted text is what is staged."""
    (in_repo / "a.py").write_text("x=1\n")
    git("add", "a.py")
    assert pre_commit.main() == 0
    assert (in_repo / "a.py").read_text() == "x = 1\n"
    assert git("show", ":a.py") == "x = 1\n"


def test_pre_commit_fails_on_an_error_ruff_cannot_fix(
    in_repo: Path, git: Git, capfd: pytest.CaptureFixture[str]
) -> None:
    """An undefined name cannot be fixed, so the commit is refused."""
    (in_repo / "a.py").write_text("x = y\n")
    git("add", "a.py")
    assert pre_commit.main() == 1
    assert "F821" in capfd.readouterr().out


def test_pre_commit_refuses_a_staged_file_with_unstaged_changes(
    in_repo: Path, git: Git, capsys: pytest.CaptureFixture[str]
) -> None:
    """Re-staging would commit the unstaged half too, so the hook stops before formatting."""
    (in_repo / "a.py").write_text("x=1\n")
    git("add", "a.py")
    (in_repo / "a.py").write_text("x=2\n")
    assert pre_commit.main() == 1
    assert "a.py" in capsys.readouterr().err
    assert git("show", ":a.py") == "x=1\n"


def test_pre_commit_refuses_a_suppression_comment(
    in_repo: Path, git: Git, capfd: pytest.CaptureFixture[str]
) -> None:
    """A suppression ruff itself accepts is still refused."""
    (in_repo / "a.py").write_text("import os  # noqa: F401\n")
    git("add", "a.py")
    assert pre_commit.main() == 1
    assert "a.py:1: noqa" in capfd.readouterr().out


def test_a_missing_tool_is_an_error() -> None:
    """A tool that is not on PATH raises instead of being skipped."""
    with pytest.raises(FileNotFoundError, match="not on PATH"):
        pre_commit.executable("no-such-tool-anywhere")


def test_the_launchers_run(git_repo: Path, tmp_path: Path) -> None:
    """Git runs the launchers by name: commit-msg refuses a bad message, pre-commit passes."""
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text("add stuff\n")
    commit_msg = subprocess.run(
        [str(HOOKS / "commit-msg"), str(message_file)],
        cwd=git_repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert commit_msg.returncode == 1
    assert "type(scope): subject" in commit_msg.stderr
    pre = subprocess.run([str(HOOKS / "pre-commit")], cwd=git_repo, check=False)
    assert pre.returncode == 0


def test_a_commit_runs_both_hooks(git_repo: Path, git: Git) -> None:
    """With core.hooksPath set, git itself refuses a bad message and accepts a good one."""
    git("config", "core.hooksPath", str(HOOKS))
    (git_repo / "a.py").write_text("x=1\n")
    git("add", "a.py")
    with pytest.raises(subprocess.CalledProcessError) as refused:
        git("commit", "--quiet", "-m", "bad")
    assert "type(scope): subject" in refused.value.stderr
    git("commit", "--quiet", "-m", "feat(runs): add a")
    assert git("show", "HEAD:a.py") == "x = 1\n"
