"""PreToolUse on edits: refuses the files that are never edited by hand, asks about guard rails.

Refused: `uv.lock` (uv writes it), `.env` and its local variants (secrets the user keeps),
and a migration git already tracks (an applied migration is never changed; a new one is
written instead). Asked: the Claude Code setup, the git hooks, `pyproject.toml` and
`CLAUDE.md`, so the user sees every change to the checks themselves. A folder that holds
any of these (`.claude`, `migrations`, the repo root) is judged like what it holds.

A guard that cannot decide blocks the edit rather than letting it through.
"""

import subprocess
from collections.abc import Set
from pathlib import Path, PurePosixPath

from hook_io import (
    Decision,
    JsonObject,
    executable,
    field,
    permission,
    project_dir,
    project_path,
    run_guard,
    text_field,
)

MIGRATIONS = "migrations/versions/"
DENIED_FILES = ("uv.lock",)
ASKED = (".claude", ".githooks", "pyproject.toml", "CLAUDE.md")


def is_env_file(name: str) -> bool:
    """`.env` and its local variants; `.env.example` is documentation and stays editable."""
    folded = name.casefold()
    return folded == ".env" or (folded.startswith(".env.") and folded != ".env.example")


def covers(path: str, guarded: str) -> bool:
    """Whether a change to `path` reaches `guarded`: it is the file, or a folder holding it.

    Both are compared case-folded, because macOS's default file system treats `UV.LOCK`
    and `uv.lock` as one file.
    """
    path, guarded = path.casefold(), guarded.casefold()
    return (
        path in {guarded, "."} or guarded.startswith(path + "/") or path.startswith(guarded + "/")
    )


def judge(path: str, tracked: Set[str]) -> tuple[Decision, str]:
    """The decision for a repo path (a file or a folder), with the reason Claude is shown."""
    if any(covers(path, name) for name in DENIED_FILES):
        return "deny", "uv.lock is written by uv: change dependencies with `uv add` or `uv remove`."
    if is_env_file(PurePosixPath(path).name):
        return "deny", f"{path} holds local secrets: the user edits it, never Claude."
    migrations = [name for name in tracked if name.startswith(MIGRATIONS)]
    if any(covers(path, name) for name in migrations):
        return "deny", f"{path} is or holds an applied migration: write a new migration instead."
    if any(covers(path, name) for name in ASKED):
        return "ask", f"{path} is one of the repo's guard rails, so the user confirms the change."
    return "allow", ""


def decide(path: str, tracked: Set[str]) -> Decision:
    """Whether a change to `path` (as the repo names it) is allowed, asked about or refused."""
    return judge(path, tracked)[0]


def tracked_migrations(root: Path) -> frozenset[str]:
    """The migrations git already tracks, which count as applied."""
    listing = subprocess.run(
        [executable("git"), "ls-files", "-z", "--", MIGRATIONS],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return frozenset(name for name in listing.stdout.split("\0") if name)


def handle(event: JsonObject) -> int:
    """Answers one edit."""
    notebook = field(event, "tool_input", "notebook_path")
    target = notebook if isinstance(notebook, str) else text_field(event, "tool_input", "file_path")
    root = project_dir()
    path = project_path(target, root, root)
    if path is not None:
        permission(*judge(path, tracked_migrations(root)))
    return 0


def main() -> int:
    """Reads the event from stdin and answers it."""
    return run_guard(handle)


if __name__ == "__main__":
    raise SystemExit(main())
