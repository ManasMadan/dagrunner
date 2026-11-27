"""Tests for the shell command guard."""

import io
import json
from pathlib import Path

import pytest

import bash_guard

TRACKED = {"migrations/versions/0001_initial.py"}


@pytest.mark.parametrize(
    ("command", "refused"),
    [
        ("git commit --no-verify -m x", True),
        ("git commit -n -m x", True),
        ("git commit -anm x", True),
        ("git push --no-verify", True),
        ("git config core.hooksPath /dev/null", True),
        ("git config --unset core.hooksPath", True),
        ("git -c core.hooksPath=/dev/null commit -m x", True),
        ("echo X=1 >> .env", True),
        ("sed -i s/a/b/ uv.lock", True),
        ("rm migrations/versions/0001_initial.py", True),
        ("tee .claude/settings.json < x", True),
        ("cp /tmp/x pyproject.toml", True),
        ("FOO=1 sudo truncate -s 0 uv.lock", True),
        ("make lint && rm -f uv.lock", True),
        ("make lint\nrm uv.lock", True),
        ("git commit --no-ve -m x", True),
        ("git commit --no-verif -m x", True),
        ("git push --no-veri", True),
        ("git commit --no-v -m x", False),
        ("git --git-dir .git commit -n -m x", True),
        ("git --work-tree . --namespace n commit --no-verify -m x", True),
        ("git --exec-path /usr/lib/git-core --super-prefix p/ push --no-verify", True),
        ("git --config-env core.hooksPath=HOOKS commit -m x", True),
        ("sh -c 'rm uv.lock'", True),
        ('bash -lc "git commit -n -m x"', True),
        ("zsh -c 'echo x > .claude/settings.json'", True),
        ("eval rm uv.lock", True),
        ("eval 'git push --no-verify'", True),
        ("bash -c 'make lint'", False),
        ("bash --norc -c 'rm uv.lock'", True),
        ("bash scripts/demo/one.sh", False),
        ("bash -l", False),
        ("bash -c", False),
        ("sed --in-place=.bak s/a/b/ uv.lock", True),
        ("sed --in-place s/a/b/ uv.lock", True),
        ("sed -Ei s/a/b/ uv.lock", True),
        ("sed -ni s/a/b/p uv.lock", True),
        ("sed -i.bak s/a/b/ uv.lock", True),
        ("sed -E s/a/b/ uv.lock", False),
        ("git config core.hooksPath core.hookspath", True),
        ("git config core.hooksPath CORE.HOOKSPATH", True),
        ("rm -rf .claude", True),
        ("rm -rf .githooks", True),
        ("rm -rf migrations/versions", True),
        ("rm -rf migrations", True),
        ("rm -rf .", True),
        ("mv UV.LOCK x", True),
        ("cat .env", True),
        ("grep KEY config/.env.local", True),
        ("source .env", True),
        ("python -c pass < .env", True),
        ("cat .env.example", False),
        ("cp .env.example /tmp/example", False),
        ("cat uv.lock", False),
        ("uv add httpx", False),
        ("git commit -m 'feat(runs): x'", False),
        ("git commit -m -n", False),
        ("git commit -mnot-a-flag", False),
        ("git commit -a -m x", False),
        ("git push -n", False),
        ("git config --get core.hooksPath", False),
        ("git config core.hooksPath", False),
        ("git -C . status", False),
        ("git", False),
        ("make lint", False),
        ("cp uv.lock /tmp/uv.lock", False),
        ("sed s/a/b/ uv.lock", False),
        ("rm migrations/versions/0002_new.py", False),
        ("echo hi > /tmp/out.txt", False),
        ("", False),
    ],
)
def test_bash_guard(command: str, refused: bool) -> None:
    """Hook skipping, hook path changes and writes to guarded files are refused."""
    assert (bash_guard.decide(command, tracked=TRACKED) is not None) is refused


def test_unbalanced_quotes_are_still_read() -> None:
    """A command shlex cannot split, like a here-document with an apostrophe, is still checked."""
    assert bash_guard.decide("git commit --no-verify -m \"it's\nfine", TRACKED) is not None
    assert bash_guard.decide("git commit -m \"it's\nfine", TRACKED) is None


def test_paths_are_read_from_the_shell_s_directory() -> None:
    """A relative path is resolved from where the command runs."""
    root = Path("/repo")
    assert bash_guard.decide("rm ../uv.lock", TRACKED, root, root / "core") is not None
    assert bash_guard.decide("rm uv.lock", TRACKED, root, root / "core") is None


def test_main_fails_closed_when_it_cannot_decide(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Without a project directory the guard cannot judge, so it blocks (exit 2) and says why."""
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    event = {"cwd": "/", "tool_input": {"command": "make lint"}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    assert bash_guard.main() == 2
    assert "CLAUDE_PROJECT_DIR" in caplog.text  # logged with its traceback, which reaches stderr


def test_main_denies_with_the_reason(
    git_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refused command is a deny answer; an allowed one prints nothing."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(git_repo))
    for command, expected in [("git commit -n -m x", "deny"), ("make lint", None)]:
        event = {"cwd": str(git_repo), "tool_input": {"command": command}}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
        assert bash_guard.main() == 0
        out = capsys.readouterr().out
        decision: object = (
            json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None
        )
        assert decision == expected
