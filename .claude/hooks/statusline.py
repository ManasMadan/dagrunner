"""The status line: `dagrunner · <branch> · <n> changed · <model>`.

Claude Code runs it after each message with the session as JSON on stdin, so it makes
two quick git calls and nothing slower.
"""

import subprocess
import sys
from pathlib import Path

from hook_io import JsonObject, executable, run, text_field


def git(root: Path, *args: str) -> str:
    """The output of one git command in `root`."""
    done = subprocess.run(
        [executable("git"), *args], cwd=root, capture_output=True, text=True, check=True
    )
    return done.stdout


def status_line(root: Path, model: str) -> str:
    """The line for a checkout and a model."""
    branch = git(root, "branch", "--show-current").strip() or "detached"
    changed = len(git(root, "status", "--porcelain=v1").splitlines())
    return f"dagrunner · {branch} · {changed} changed · {model}"


def handle(event: JsonObject) -> int:
    """Prints the status line for the session."""
    root = Path(text_field(event, "workspace", "project_dir"))
    sys.stdout.write(status_line(root, text_field(event, "model", "display_name")) + "\n")
    return 0


def main() -> int:
    """Reads the session from stdin and prints the line."""
    return run(handle)


if __name__ == "__main__":
    raise SystemExit(main())
