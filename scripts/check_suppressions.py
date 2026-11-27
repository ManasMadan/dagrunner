"""Finds the comments and markers that switch a check off.

The code standard allows none: no type-checker or ruff ignore comments, no coverage
pragmas, no skipped or expected-to-fail tests and no `cast`. ruff and basedpyright cannot
refuse these themselves, so this scan does, in `make lint`, the pre-commit hook and the
Claude Code hooks.

Comments are read with `tokenize` and markers with `ast`, so the same words inside a
string are never reported. Imports are followed, so `from pytest import mark`,
`import typing as t` and `from unittest import skip` are caught under their local names.

What it cannot see, because it reads the source without running it: a marker or `cast`
reached through `getattr` or a variable (`m = pytest.mark`), a skip raised at run time
(`raise unittest.SkipTest`, `self.skipTest(...)`), and checks switched off in a config
file rather than in the code. Review catches those.

Run as `python -m scripts.check_suppressions [file ...]`; with no files it scans every
Python file git tracks. The pre-commit hook and the Claude Code hooks run this file by
its path, so it imports nothing from the repo.
"""

import ast
import io
import re
import shutil
import subprocess
import sys
import tokenize
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

COMMENT_KINDS = (
    ("type-ignore", re.compile(r"#\s*type:\s*ignore", re.IGNORECASE)),
    ("pyright-ignore", re.compile(r"#\s*(based)?pyright:\s*ignore", re.IGNORECASE)),
    # Any other type-checker comment changes the settings for one file, which is a
    # relaxation of the strict mode the whole repo runs in.
    ("pyright-config", re.compile(r"#\s*(based)?pyright:(?!\s*ignore)", re.IGNORECASE)),
    ("noqa", re.compile(r"#\s*(ruff\s*:\s*)?noqa\b", re.IGNORECASE)),
    ("no-cover", re.compile(r"#\s*pragma[:\s]?\s*no\s*(cover|branch)", re.IGNORECASE)),
)
MARK_KINDS = {"skip": "skip", "skipif": "skipif", "xfail": "xfail"}
# The names each module exports that switch a check off, and the kind each one is.
MODULE_KINDS = {
    "pytest": {"skip": "skip-call", "importorskip": "skip-call", "xfail": "xfail"},
    "typing": {"cast": "cast"},
    "typing_extensions": {"cast": "cast"},
    "unittest": {
        "skip": "skip",
        "skipIf": "skip",
        "skipUnless": "skip",
        "expectedFailure": "xfail",
    },
}


@dataclass(frozen=True)
class Finding:
    """One suppression: the line it is on and what kind it is."""

    line: int
    kind: str


@dataclass(frozen=True)
class Names:
    """What the source calls the modules above, and `pytest.mark`, after its imports."""

    modules: dict[str, str]
    marks: frozenset[str]


def _comment_findings(source: str) -> list[Finding]:
    """Reports the suppression comments, read as comment tokens."""
    findings: list[Finding] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        findings.extend(
            Finding(token.start[0], kind)
            for kind, pattern in COMMENT_KINDS
            if pattern.search(token.string)
        )
    return findings


def _names(tree: ast.AST) -> Names:
    """The local names bound to the watched modules and to `pytest.mark`."""
    modules = {module: module for module in MODULE_KINDS}
    marks: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(
                (alias.asname or alias.name, alias.name)
                for alias in node.names
                if alias.name in MODULE_KINDS
            )
        elif isinstance(node, ast.ImportFrom) and node.module == "pytest":
            marks.update(alias.asname or alias.name for alias in node.names if alias.name == "mark")
    return Names(modules, frozenset(marks))


def _node_kind(node: ast.AST, names: Names) -> str | None:
    """Names the suppression a syntax node is, if it is one."""
    if isinstance(node, ast.ImportFrom):
        exported = MODULE_KINDS.get(node.module or "", {})
        kinds = [exported[alias.name] for alias in node.names if alias.name in exported]
        return kinds[0] if kinds else None
    if not isinstance(node, ast.Attribute):
        return None
    owner = node.value
    is_mark = (isinstance(owner, ast.Attribute) and owner.attr == "mark") or (
        isinstance(owner, ast.Name) and owner.id in names.marks
    )
    if is_mark:
        return MARK_KINDS.get(node.attr)
    if isinstance(owner, ast.Name) and owner.id in names.modules:
        return MODULE_KINDS[names.modules[owner.id]].get(node.attr)
    return None


def find_suppressions(source: str) -> list[Finding]:
    """Lists every suppression in a Python source, in the order they appear."""
    findings = _comment_findings(source)
    tree = ast.parse(source)
    names = _names(tree)
    for node in ast.walk(tree):
        kind = _node_kind(node, names)
        if kind is not None and isinstance(node, ast.stmt | ast.expr):
            findings.append(Finding(node.lineno, kind))
    return sorted(findings, key=lambda finding: finding.line)


def executable(name: str) -> str:
    """The full path of a tool on PATH; a missing tool is an error, not a skipped check."""
    path = shutil.which(name)
    if path is None:
        raise FileNotFoundError(f"{name} is not on PATH")
    return path


def tracked_python_files() -> list[str]:
    """The Python files git tracks in the current checkout that are still on disk."""
    listing = subprocess.run(
        [executable("git"), "ls-files", "-z", "--", "*.py"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [name for name in listing.stdout.split("\0") if name and Path(name).is_file()]


def main(argv: Sequence[str]) -> int:
    """Prints each suppression as `path:line: kind` and exits 1 when there is one."""
    paths = list(argv) or tracked_python_files()
    found = 0
    for path in paths:
        for finding in find_suppressions(Path(path).read_text(encoding="utf-8")):
            sys.stdout.write(f"{path}:{finding.line}: {finding.kind}\n")
            found += 1
    if found:
        sys.stdout.write(
            f"{found} suppression(s) found. Fix what the check reports instead of "
            "switching it off.\n"
        )
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
