"""PreToolUse on shell commands: refuses the commands that would get around the other guards.

Refused: skipping the git hooks (`--no-verify`, or any abbreviation git accepts, on a
commit or push; `-n` on a commit), changing `core.hooksPath`, any command that names an
env file other than `.env.example` (reading one would print secrets), and a write (`>`,
`>>`, `tee`, `sed -i`, `rm`, `mv`, `cp`, `truncate`) aimed at a file or folder
`guard_files` refuses or asks about. A command string passed to `sh -c`, `bash -c`,
`zsh -c` or `eval` is checked the same way. Everything else goes on to the usual
permission rules. A guard that cannot decide blocks the command.

The command is split the way a shell would split it, into one segment per command. This
reads what a command plainly says; it is a guard rail, not a sandbox. Known gaps, left to
the permission prompt and to review: git settings passed through `GIT_CONFIG_*`
variables, writers it does not know (`perl -pi`, `dd of=`, `ln -sf`, `install`,
`git diff --output`), wrapper options such as `sudo -u <user>` (the user name is read as
the program), and anything built at run time (variables, command substitution, scripts).
"""

import re
import shlex
from collections.abc import Iterator, Sequence, Set
from pathlib import Path, PurePosixPath

import guard_files
from hook_io import JsonObject, permission, project_dir, project_path, run_guard, text_field

WRAPPERS = frozenset({"sudo", "env", "command", "exec", "nohup", "time"})
# git commit's short options that take a value, so a later letter in `-mfoo` is not a flag.
COMMIT_VALUE_LETTERS = frozenset("mFCct")
COMMIT_VALUE_OPTIONS = frozenset({"-m", "-F", "-C", "-c", "-t", "--message", "--file"})
# git's global options that take their value as the next word.
GIT_VALUE_OPTIONS = frozenset(
    {
        "-C",
        "-c",
        "--git-dir",
        "--work-tree",
        "--namespace",
        "--exec-path",
        "--super-prefix",
        "--config-env",
    }
)
NO_VERIFY = "--no-verify"
# git takes any unambiguous prefix of a long option; `--no-v` could still be `--no-verbose`.
SHORTEST_NO_VERIFY = len("--no-v") + 1
SHELLS = frozenset({"sh", "bash", "zsh"})
HOOKS_PATH_KEY = "core.hookspath"
CONFIG_READS = frozenset({"--get", "--get-all", "get"})
CONFIG_WRITES = frozenset({"--unset", "--unset-all", "--replace-all", "--add", "set", "unset"})
WRITERS_OF_EVERY_ARGUMENT = frozenset({"tee", "rm", "mv", "truncate"})


def tokens(command: str) -> list[str]:
    """Splits a command into words and shell operators."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        # Unbalanced quotes, as in a here-document with an apostrophe: split on spaces and
        # operators instead, which still sees every flag and file name.
        words = re.findall(r"[;&|()<>]+|[^\s;&|()<>]+", command)
        return [word.strip("'\"") for word in words]


def is_operator(token: str) -> bool:
    """A shell operator such as `&&`, `|` or `>>`."""
    return bool(token) and all(char in ";&|()<>" for char in token)


def segments(command: str) -> Iterator[tuple[list[str], list[str], list[str]]]:
    """Each simple command: its words, the files it writes to and the files it reads from."""
    words: list[str] = []
    outputs: list[str] = []
    inputs: list[str] = []
    items = iter(tokens(command))
    for token in items:
        if not is_operator(token):
            words.append(token)
        elif ">" in token:
            outputs.append(next(items, ""))
        elif "<" in token:
            inputs.append(next(items, ""))
        else:
            yield words, outputs, inputs
            words, outputs, inputs = [], [], []
    yield words, outputs, inputs


def program(words: Sequence[str]) -> list[str]:
    """The words from the program name on, past variable assignments and wrappers."""
    index = 0
    while index < len(words) and ("=" in words[index] or words[index] in WRAPPERS):
        index += 1
    return list(words[index:])


def git_parts(args: Sequence[str]) -> tuple[list[str], str, list[str]]:
    """git's global options, its subcommand and the subcommand's arguments."""
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in GIT_VALUE_OPTIONS else 1
    return list(args[:index]), (args[index] if index < len(args) else ""), list(args[index + 1 :])


def is_no_verify(arg: str) -> bool:
    """`--no-verify` or an abbreviation of it that git would accept."""
    return len(arg) >= SHORTEST_NO_VERIFY and NO_VERIFY.startswith(arg)


def skips_commit_hooks(args: Sequence[str]) -> bool:
    """Whether `git commit` arguments include `--no-verify` or `-n`."""
    items = iter(args)
    for arg in items:
        if is_no_verify(arg):
            return True
        if arg in COMMIT_VALUE_OPTIONS:
            next(items, "")
        elif arg.startswith("-") and not arg.startswith("--"):
            for letter in arg[1:]:
                if letter == "n":
                    return True
                if letter in COMMIT_VALUE_LETTERS:
                    break
    return False


def changes_hooks_path(options: Sequence[str], subcommand: str, args: Sequence[str]) -> bool:
    """Whether a git command sets, unsets or overrides core.hooksPath."""
    if any(HOOKS_PATH_KEY in option.lower() for option in options):
        return True
    if subcommand != "config":
        return False
    # A list, not a set: `git config core.hooksPath core.hookspath` sets the key to a value
    # spelt like the key, and a set would fold the two into one word that looks like a read.
    lowered = [arg.lower() for arg in args]
    if HOOKS_PATH_KEY not in lowered or CONFIG_READS.intersection(lowered):
        return False
    if CONFIG_WRITES.intersection(lowered):
        return True
    # `git config core.hooksPath` with no value only reads it.
    return [arg for arg in lowered if not arg.startswith("-")] != [HOOKS_PATH_KEY]


def git_reason(args: Sequence[str]) -> str | None:
    """Why a git command is refused, if it is."""
    options, subcommand, rest = git_parts(args)
    if changes_hooks_path(options, subcommand, rest):
        return "core.hooksPath stays at .githooks, where `make setup` points it."
    if subcommand == "commit" and skips_commit_hooks(rest):
        return "Commits go through the git hooks: drop --no-verify / -n and fix what they report."
    if subcommand == "push" and any(is_no_verify(arg) for arg in rest):
        return "Pushes go through the git hooks: drop --no-verify."
    return None


def is_in_place(word: str) -> bool:
    """Whether a sed option edits in place: `--in-place[=SUFFIX]`, or `i` in a short cluster.

    sed reads `-Ei` and `-ni` as `-E -i` and `-n -i`, so any cluster holding an `i` counts.
    """
    if word.startswith("--"):
        return word.startswith("--in-place")
    return word.startswith("-") and "i" in word[1:]


def written_files(words: Sequence[str]) -> list[str]:
    """The files a writing command (tee, sed -i, rm, mv, cp, truncate) changes."""
    if not words:
        return []
    name = PurePosixPath(words[0]).name
    operands = [word for word in words[1:] if not word.startswith("-")]
    in_place = any(is_in_place(word) for word in words[1:])
    if name in WRITERS_OF_EVERY_ARGUMENT or (name == "sed" and in_place):
        return operands
    if name == "cp":
        return operands[-1:]
    return []


def inner_command(args: Sequence[str]) -> str | None:
    """The command string `sh -c`, `bash -c`, `zsh -c` or `eval` would run, if any."""
    if not args:
        return None
    name = PurePosixPath(args[0]).name
    if name == "eval":
        return " ".join(args[1:])
    if name not in SHELLS:
        return None
    for index, arg in enumerate(args[1:], start=1):
        if not arg.startswith("-"):
            return None
        if not arg.startswith("--") and "c" in arg:
            return args[index + 1] if index + 1 < len(args) else None
    return None


def names_env_file(words: Sequence[str]) -> bool:
    """Whether any word is the path of an env file other than `.env.example`."""
    return any(guard_files.is_env_file(PurePosixPath(word).name) for word in words)


def segment_reason(
    words: list[str], outputs: list[str], inputs: list[str], where: tuple[Set[str], Path, Path]
) -> str | None:
    """Why one simple command is refused, if it is."""
    tracked, root, cwd = where
    args = program(words)
    inner = inner_command(args)
    if inner is not None:
        return decide(inner, tracked, root, cwd)
    if args and PurePosixPath(args[0]).name == "git":
        reason = git_reason(args[1:])
        if reason is not None:
            return reason
    if names_env_file([*args, *outputs, *inputs]):
        return "Env files other than .env.example hold secrets: never read or write them."
    for target in [*outputs, *written_files(args)]:
        path = project_path(target, root, cwd)
        if path is None:
            continue
        decision, reason = guard_files.judge(path, tracked)
        if decision != "allow":
            return f"This command writes to a guarded file. {reason}"
    return None


def decide(command: str, tracked: Set[str], root: Path = Path(), cwd: Path = Path()) -> str | None:
    """Why a shell command is refused, or None when the usual permission rules apply."""
    for words, outputs, inputs in segments(command):
        reason = segment_reason(words, outputs, inputs, (tracked, root, cwd))
        if reason is not None:
            return reason
    return None


def handle(event: JsonObject) -> int:
    """Answers one shell command."""
    command = text_field(event, "tool_input", "command")
    root = project_dir()
    cwd = Path(text_field(event, "cwd"))
    reason = decide(command, guard_files.tracked_migrations(root), root, cwd)
    if reason is not None:
        permission("deny", reason)
    return 0


def main() -> int:
    """Reads the event from stdin and answers it."""
    return run_guard(handle)


if __name__ == "__main__":
    raise SystemExit(main())
