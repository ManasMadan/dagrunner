"""Stop: runs the fast checks on the Python files the working tree changed.

On the changed `.py` files it runs `ruff check`, `ruff format --check` and basedpyright,
and the unit tests in the `tests/` folders beside them (with the conventions test for a
change under `core/`, `modules/` or `apps/`). A failure is sent back to Claude
(exit 2) once: when Claude Code says this stop already follows one of ours
(`stop_hook_active`), the hook lets the turn end, so a stuck turn cannot loop.

Integration tests need Docker and minutes, so they are left to `make test-integration`.
"""

import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from hook_io import JsonObject, executable, field, project_dir, run

OUTPUT_LINES = 60
NO_TESTS_COLLECTED = 5
CONVENTIONS_TEST = "tests/test_conventions.py"
LAYOUT_CHECKED = frozenset({"core", "modules", "apps"})


def changed_python_files(root: Path) -> list[str]:
    """The `.py` files git sees as changed or new, that still exist."""
    listing = subprocess.run(
        [executable("git"), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    entries = iter(listing.stdout.split("\0"))
    files: list[str] = []
    for entry in entries:
        if not entry:
            continue
        status, name = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            next(entries, "")  # the name it was renamed or copied from
        if name.endswith(".py") and (root / name).is_file():
            files.append(name)
    return sorted(files)


def unit_test_paths(files: Sequence[str], root: Path) -> list[str]:
    """The `tests/` folder each file sits in, or the nearest one beside a folder above it.

    A module keeps its tests in one `tests/` folder beside its role folders, so a change to
    `modules/runs/services/x.py` runs `modules/runs/tests`. The layout rules in
    `tests/test_conventions.py` cover every file under `core/`, `modules/` and `apps/`, so a
    change there runs that test too.
    """
    folders: set[str] = set()
    for name in files:
        path = PurePosixPath(name)
        if path.parts[0] in LAYOUT_CHECKED and (root / CONVENTIONS_TEST).is_file():
            folders.add(CONVENTIONS_TEST)
        if "tests" in path.parts:
            folders.add(str(PurePosixPath(*path.parts[: path.parts.index("tests") + 1])))
            continue
        nearest = next((p for p in path.parents if (root / p / "tests").is_dir()), None)
        if nearest is not None:
            folders.add(str(nearest / "tests"))
    return sorted(folders)


@dataclass(frozen=True)
class Check:
    """One check: its name, its command line and the exit codes that count as a pass."""

    name: str
    command: list[str]
    passing: frozenset[int] = frozenset({0})


def checks_for(files: Sequence[str], root: Path) -> list[Check]:
    """The checks to run for these files."""
    tool = [sys.executable, "-m"]
    checks = [
        Check("ruff check", [*tool, "ruff", "check", "--force-exclude", "--quiet", *files]),
        Check("ruff format", [*tool, "ruff", "format", "--check", "--force-exclude", *files]),
        Check("basedpyright", [*tool, "basedpyright", *files]),
    ]
    folders = unit_test_paths(files, root)
    if folders:
        # pytest exits 5 when a tests/ folder holds no tests yet, which is not a failure.
        passing = frozenset({0, NO_TESTS_COLLECTED})
        checks.append(Check("unit tests", [*tool, "pytest", "-q", *folders], passing))
    return checks


def failures(root: Path) -> list[str]:
    """The output of each check that failed, last lines only."""
    files = changed_python_files(root)
    if not files:
        return []
    found: list[str] = []
    for check in checks_for(files, root):
        done = subprocess.run(check.command, cwd=root, capture_output=True, text=True, check=False)
        if done.returncode not in check.passing:
            tail = (done.stdout + done.stderr).strip().splitlines()[-OUTPUT_LINES:]
            found.append(f"## {check.name}\n" + "\n".join(tail))
    return found


def handle(event: JsonObject) -> int:
    """Checks the turn's changes, unless this stop already follows a check of ours."""
    if field(event, "stop_hook_active") is True:
        return 0
    found = failures(project_dir())
    if not found:
        return 0
    sys.stderr.write(
        "The fast checks fail on the Python files you changed. Fix them before finishing.\n\n"
        + "\n\n".join(found)
        + "\n"
    )
    return 2


def main() -> int:
    """Reads the event from stdin and answers it."""
    return run(handle)


if __name__ == "__main__":
    raise SystemExit(main())
