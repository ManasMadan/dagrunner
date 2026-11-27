"""Tests for the suppression scan the formatter hook runs."""

from pathlib import Path

from suppressions import scan


def test_scan_reports_a_suppression_with_its_line(tmp_path: Path) -> None:
    """A new ignore comment is reported with the file and line."""
    path = tmp_path / "a.py"
    path.write_text("x: int = 'a'  # type: ignore\n")
    found = scan(path)
    assert found is not None
    assert f"{path}:1: type-ignore" in found


def test_scan_passes_clean_and_other_files(tmp_path: Path) -> None:
    """Clean Python, other files and deleted files have nothing to report."""
    clean = tmp_path / "a.py"
    clean.write_text("x = 1\n")
    notes = tmp_path / "notes.md"
    notes.write_text("# noqa\n")
    for path in (clean, notes, tmp_path / "gone.py"):
        assert scan(path) is None
