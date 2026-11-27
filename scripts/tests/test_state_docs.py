import runpy
import sys
from pathlib import Path

import pytest

from scripts.state_docs import main, render

REPO = Path(__file__).parents[2]


def test_state_docs_are_current() -> None:
    assert (REPO / "docs" / "state-machines.md").read_text() == render()


def test_main_writes_the_default_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    assert main([]) == 0
    assert (tmp_path / "docs" / "state-machines.md").read_text() == render()


def test_run_as_a_module_writes_the_file_it_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "machines.md"
    monkeypatch.setattr(sys, "argv", ["state_docs", str(out)])
    # This file already imported the module; runpy wants to run a fresh copy as __main__.
    monkeypatch.delitem(sys.modules, "scripts.state_docs")
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("scripts.state_docs", run_name="__main__")
    assert exit_info.value.code == 0
    assert out.read_text() == render()
