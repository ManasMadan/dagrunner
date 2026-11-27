"""Tests for the suppression scan."""

from pathlib import Path

import pytest

from conftest import Git
from scripts.check_suppressions import Finding, executable, find_suppressions, main

# One of each kind, in this order, then the same words where they are only text.
SAMPLE = """\
import pytest
import typing
x: int = "a"  # type: ignore[assignment]
y: int = "b"  # pyright: ignore[reportAssignmentType]
import os  # noqa: F401
if x:  # pragma: no cover
    pass
@pytest.mark.skip
def test_a() -> None: ...
@pytest.mark.skipif(True, reason="r")
def test_b() -> None: ...
@pytest.mark.xfail
def test_c() -> None: ...
def test_d() -> None:
    pytest.skip("not now")
z = typing.cast(int, x)
TEXT = "# type: ignore # noqa pytest.mark.skip pragma: no cover"
# a comment about markers in general is fine
"""


def test_find_suppressions() -> None:
    """Every kind is found on its own line, and text inside a string is not."""
    kinds = [finding.kind for finding in find_suppressions(SAMPLE)]
    assert kinds == [
        "type-ignore",
        "pyright-ignore",
        "noqa",
        "no-cover",
        "skip",
        "skipif",
        "xfail",
        "skip-call",
        "cast",
    ]
    assert find_suppressions(SAMPLE)[0] == Finding(line=3, kind="type-ignore")


def test_a_cast_imported_by_name_is_found() -> None:
    """`from typing import cast` counts, while other names from typing do not."""
    source = "from typing import cast\nfrom typing import Final\n"
    assert find_suppressions(source) == [Finding(line=1, kind="cast")]


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("# pyright: basic\n", "pyright-config"),
        ("# pyright: reportAny=false\n", "pyright-config"),
        ("# basedpyright: strict\n", "pyright-config"),
        ("from pytest import mark\n@mark.skip\ndef t() -> None: ...\n", "skip"),
        ("from pytest import mark as m\n@m.xfail\ndef t() -> None: ...\n", "xfail"),
        ("import pytest as pt\npt.skip('x')\n", "skip-call"),
        ("from pytest import skip\n", "skip-call"),
        ("from pytest import importorskip as need\n", "skip-call"),
        ("from pytest import xfail\n", "xfail"),
        ("import typing as t\nx = t.cast(int, 1)\n", "cast"),
        ("from typing_extensions import cast\n", "cast"),
        ("import unittest\n@unittest.skip('x')\ndef t() -> None: ...\n", "skip"),
        ("import unittest as u\n@u.skipIf(True, 'x')\ndef t() -> None: ...\n", "skip"),
        ("import unittest\n@unittest.expectedFailure\ndef t() -> None: ...\n", "xfail"),
        ("from unittest import skipUnless\n", "skip"),
    ],
)
def test_aliases_and_file_level_comments_are_found(source: str, kind: str) -> None:
    """Imported aliases, other spellings and file-level type-checker settings still count."""
    assert [finding.kind for finding in find_suppressions(source)] == [kind]


def test_clean_source_has_no_findings() -> None:
    """Ordinary code, other pytest calls and other marks are not suppressions."""
    source = "import pytest\n@pytest.mark.parametrize('a', [1])\ndef t(a: int) -> None:\n"
    source += "    pytest.raises(ValueError)\n    mark.skip\n"
    assert find_suppressions(source) == []
    imports = (
        "from pytest import mark, raises\n@mark.parametrize('a', [1])\ndef t(a: int) -> None:\n"
    )
    imports += "    raises(ValueError)\nimport typing as t\nx: t.Final = 1\nimport unittest\n"
    imports += "class T(unittest.TestCase): ...\n"
    assert find_suppressions(imports) == []


def test_cli_lists_file_and_line_and_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command line names each file and line, and fails."""
    bad = tmp_path / "bad.py"
    bad.write_text("import os  # noqa: F401\n")
    good = tmp_path / "good.py"
    good.write_text("x = 1\n")
    assert main([str(bad), str(good)]) == 1
    out = capsys.readouterr().out
    assert f"{bad}:1: noqa" in out
    assert str(good) not in out


def test_cli_passes_on_clean_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """No findings, no output, exit 0."""
    good = tmp_path / "good.py"
    good.write_text("x = 1\n")
    assert main([str(good)]) == 0
    assert capsys.readouterr().out == ""


def test_cli_scans_every_tracked_file_when_given_none(
    git_repo: Path,
    git: Git,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With no arguments it reads `git ls-files`, skipping a tracked file deleted on disk."""
    (git_repo / "a.py").write_text("x = 1  # type: ignore\n")
    (git_repo / "gone.py").write_text("x = 1\n")
    (git_repo / "notes.txt").write_text("# noqa\n")
    git("add", ".")
    (git_repo / "gone.py").unlink()
    monkeypatch.chdir(git_repo)
    assert main([]) == 1
    assert capsys.readouterr().out.startswith("a.py:1: type-ignore\n")


def test_a_missing_tool_is_an_error() -> None:
    """A tool that is not on PATH raises instead of being skipped."""
    with pytest.raises(FileNotFoundError, match="not on PATH"):
        executable("no-such-tool-anywhere")
