"""The commit-msg hook: a commit message must be a Conventional Commit with a repo scope.

The first line reads `type(scope): subject` or `type(scope)!: subject`. The scope is a
module under `modules/`, `core`, `apps`, another top-level folder, or `repo` for root files,
so `git log` can be read per area. Merge commits and the `fixup!`, `squash!` and `amend!`
commits that `git rebase --autosquash` folds away pass as they are.
"""

import re
import sys
from collections.abc import Sequence
from pathlib import Path

TYPES = frozenset({"build", "chore", "docs", "feat", "fix", "perf", "refactor", "revert", "test"})
# One scope per feature module under modules/; `workflows` also covers the YAML folder.
MODULES = frozenset(
    {
        "dispatch",
        "graph",
        "llm",
        "retry",
        "runs",
        "schedules",
        "telemetry",
        "workers",
        "workflows",
    }
)
SCOPES = MODULES | {
    "core",
    "apps",
    "repo",
    "deps",
    "docs",
    "claude",
    "githooks",
    "scripts",
    "docker",
    "migrations",
    "tests",
    "external",
    "helpdesk",
    "managers",
}
MAX_FIRST_LINE = 100
# Lines git writes itself: merges, and the fixups `git rebase --autosquash` folds away.
PASS_THROUGH = ("Merge ", "fixup! ", "squash! ", "amend! ")
HEADER = re.compile(r"(?P<type>[a-z]+)(\((?P<scope>[^)]*)\))?!?: (?P<subject>\S.*)")


def first_line(message: str) -> str:
    """The message's first line, skipping the comment lines git leaves in the file."""
    for line in message.splitlines():
        if line.strip() and not line.startswith("#"):
            return line.rstrip()
    return ""


def check(message: str) -> str | None:
    """Says why a commit message is refused, or returns None when it is fine."""
    line = first_line(message)
    if line.startswith(PASS_THROUGH):
        return None
    if line.startswith('Revert "'):
        return 'Write a revert as `revert(scope): subject`, not git\'s `Revert "..."` line.'
    header = HEADER.fullmatch(line)
    if header is None:
        return "The first line must read `type(scope): subject`."
    if header["type"] not in TYPES:
        return f"Unknown type `{header['type']}`. Use one of: {', '.join(sorted(TYPES))}."
    scope = header["scope"]
    if scope is None:
        return "A scope is required: `type(scope): subject`."
    if scope not in SCOPES:
        return f"Unknown scope `{scope}`. Use one of: {', '.join(sorted(SCOPES))}."
    if len(line) > MAX_FIRST_LINE:
        return f"The first line is {len(line)} characters; the limit is {MAX_FIRST_LINE}."
    if line.endswith("."):
        return "The first line does not end with a period."
    return None


def main(argv: Sequence[str]) -> int:
    """Checks the message in the file git passes, printing the reason when it is refused."""
    message = Path(argv[0]).read_text(encoding="utf-8")
    reason = check(message)
    if reason is None:
        return 0
    sys.stderr.write(f"commit-msg: {reason}\n  {first_line(message)}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
