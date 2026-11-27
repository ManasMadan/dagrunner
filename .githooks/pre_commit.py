"""The pre-commit hook: formats and lints the staged Python files.

It runs `ruff format` and `ruff check --fix` on the staged `.py` files, stages the result
again, and fails if ruff or the suppression scan still reports anything. A staged file
that also has unstaged changes is refused, because staging it again would commit those
changes too.
"""

import shutil
import subprocess
import sys
from pathlib import Path

# Run by path, so the hook needs nothing from the repo on sys.path.
CHECK_SUPPRESSIONS = Path(__file__).resolve().parents[1] / "scripts" / "check_suppressions.py"


def executable(name: str) -> str:
    """The full path of a tool on PATH; a missing tool is an error, not a skipped check."""
    path = shutil.which(name)
    if path is None:
        raise FileNotFoundError(f"{name} is not on PATH")
    return path


def git_files(*args: str) -> list[str]:
    """The file names a `git diff --name-only` listing returns."""
    listing = subprocess.run(
        [executable("git"), "diff", "--name-only", "-z", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return [name for name in listing.stdout.split("\0") if name]


def tool(*args: str) -> int:
    """Runs a Python tool from this environment; its output goes straight to the terminal."""
    return subprocess.run([sys.executable, *args], check=False).returncode


def main() -> int:
    """Formats, lints and re-stages the staged Python files."""
    staged = git_files("--cached", "--diff-filter=ACMR", "--", "*.py")
    if not staged:
        return 0
    partly_staged = git_files("--", *staged)
    if partly_staged:
        names = "".join(f"  {name}\n" for name in partly_staged)
        sys.stderr.write(
            "pre-commit: these files have unstaged changes too; stage all of each file's "
            f"changes, then commit again:\n{names}"
        )
        return 1
    tool("-m", "ruff", "format", "--force-exclude", "--quiet", *staged)
    tool("-m", "ruff", "check", "--fix", "--force-exclude", "--quiet", *staged)
    subprocess.run([executable("git"), "add", "--", *staged], check=True)
    lint = tool("-m", "ruff", "check", "--force-exclude", "--quiet", *staged)
    suppressions = tool(str(CHECK_SUPPRESSIONS), *staged)
    return 1 if lint or suppressions else 0


if __name__ == "__main__":
    raise SystemExit(main())
