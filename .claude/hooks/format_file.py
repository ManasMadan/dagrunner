"""PostToolUse on edits: formats an edited Python file and reports what is left to fix.

It runs `ruff format` and `ruff check --fix` on the file, then the suppression scan on the
result. Whatever ruff could not fix, and any suppression, is sent back to Claude (exit 2)
so it is fixed in the same turn. Other files, and files ruff's settings exclude (the
docs), are left alone by ruff.
"""

import subprocess
import sys
from pathlib import Path

from hook_io import JsonObject, run, text_field
from suppressions import scan


def ruff(*args: str) -> subprocess.CompletedProcess[str]:
    """Runs ruff from this environment."""
    return subprocess.run(
        [sys.executable, "-m", "ruff", *args, "--force-exclude"],
        capture_output=True,
        text=True,
        check=False,
    )


def format_file(path: Path) -> str | None:
    """Formats and fixes one file; returns what ruff could not fix, or None."""
    if path.suffix != ".py" or not path.is_file():
        return None
    ruff("format", "--quiet", str(path))
    check = ruff("check", "--fix", "--quiet", str(path))
    return check.stdout + check.stderr if check.returncode else None


def handle(event: JsonObject) -> int:
    """Formats the file the edit touched, then scans it for suppressions."""
    path = Path(text_field(event, "tool_input", "file_path"))
    problems: list[str] = []
    left = format_file(path)
    if left is not None:
        problems.append(f"ruff could not fix everything in the file you edited:\n{left}")
    found = scan(path)
    if found is not None:
        problems.append(
            "The file you edited switches a check off, which this repo never does. Fix the "
            f"code the check reports instead:\n{found}"
        )
    if not problems:
        return 0
    sys.stderr.write("\n".join(problems))
    return 2


def main() -> int:
    """Reads the event from stdin and answers it."""
    return run(handle)


if __name__ == "__main__":
    raise SystemExit(main())
