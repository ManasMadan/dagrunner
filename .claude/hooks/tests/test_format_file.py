"""Tests for the formatter hook."""

import io
import json
from pathlib import Path

import pytest

import format_file


def run_on(path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Runs the hook on an edit of `path`."""
    event = {"tool_input": {"file_path": str(path)}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    return format_file.main()


def test_format_file_formats_python_and_reports_what_ruff_cannot_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file is formatted in place, and an undefined name is sent back with exit 2."""
    path = tmp_path / "a.py"
    path.write_text("x=y\n")
    assert run_on(path, monkeypatch) == 2
    assert path.read_text() == "x = y\n"
    assert "F821" in capsys.readouterr().err


def test_format_file_passes_a_clean_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file ruff can fully fix passes."""
    path = tmp_path / "a.py"
    path.write_text("x=1\n")
    assert run_on(path, monkeypatch) == 0
    assert path.read_text() == "x = 1\n"


def test_format_file_leaves_other_files_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Markdown, other files and deleted files are not touched."""
    notes = tmp_path / "notes.md"
    notes.write_text("```python\nx=1\n```\n")
    assert run_on(notes, monkeypatch) == 0
    assert notes.read_text() == "```python\nx=1\n```\n"
    assert run_on(tmp_path / "gone.py", monkeypatch) == 0


def test_format_file_refuses_a_suppression_after_formatting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The suppression scan runs on the formatted file, so the two never race."""
    path = tmp_path / "a.py"
    path.write_text("x: int='a'  # type: ignore\n")
    assert run_on(path, monkeypatch) == 2
    assert path.read_text() == 'x: int = "a"  # type: ignore\n'
    assert f"{path}:1: type-ignore" in capsys.readouterr().err
