"""Tests for the commit-msg hook."""

from pathlib import Path

import pytest

from commit_msg import check, first_line, main


@pytest.mark.parametrize(
    ("message", "ok"),
    [
        ("feat(workers): run a segment in a child process", True),
        ("fix(runs)!: return 409 for a second approval", True),
        ("feat(core): add the clock", True),
        ("feat(apps): wire the worker", True),
        ("feat(api): the old layer scope", False),
        ("feat(framework): the old package scope", False),
        ("docs(repo): add the design notes", True),
        ("Merge branch 'x'", True),
        ("add stuff", False),
        ("feat: no scope", False),
        ("feat(nope): unknown scope", False),
        ("feat(runs): " + "x" * 101, False),
        ("feat(runs): ends with a period.", False),
        ("feature(runs): unknown type", False),
        ("feat(runs):no space", False),
        ("fixup! feat(runs): add the runs list", True),
        ("squash! feat(runs): add the runs list", True),
        ("amend! feat(runs): add the runs list", True),
    ],
)
def test_check(message: str, ok: bool) -> None:
    """Conventional Commits with a repo scope pass; anything else is refused."""
    assert (check(message) is None) is ok


def test_a_revert_written_by_git_is_refused_with_the_right_form() -> None:
    """git's own `Revert "..."` line is refused, with a pointer to `revert(scope): ...`."""
    reason = check('Revert "feat(runs): add the runs list"')
    assert reason is not None
    assert "revert(scope):" in reason


def test_the_comment_lines_git_leaves_are_skipped() -> None:
    """The first line is the first one that is neither blank nor a git comment."""
    message = "\n# Please enter the commit message\nchore(repo): tidy up\n\nbody\n"
    assert first_line(message) == "chore(repo): tidy up"
    assert check(message) is None


def test_an_empty_message_is_refused() -> None:
    """A message with nothing but comments has no first line to accept."""
    assert first_line("# only a comment\n") == ""
    assert check("# only a comment\n") is not None


def test_main_exits_1_and_prints_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refused message exits 1 and says why, quoting the line."""
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text("add stuff\n")
    assert main([str(message_file)]) == 1
    err = capsys.readouterr().err
    assert "type(scope): subject" in err
    assert "add stuff" in err


def test_main_exits_0_for_a_good_message(tmp_path: Path) -> None:
    """An accepted message exits 0."""
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text("feat(runs): add the runs list\n")
    assert main([str(message_file)]) == 0
