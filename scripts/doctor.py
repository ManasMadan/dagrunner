"""`make doctor`: checks that this checkout is ready to work in, and says what to fix.

Each check prints `ok`, `fail` or `skipped` with a reason. The command exits 1 when any
check fails. A check that cannot apply yet (no `.env.example`, the stack not running) is
skipped rather than failed, and says why.
"""

import http.client
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TextIO

type Status = Literal["ok", "fail", "skipped"]

COMMAND_TIMEOUT_S = 10.0
API_HOST = "localhost"
# The API's port inside the Compose network; `API_HOST_PORT` can publish it on another one.
API_CONTAINER_PORT = 8000
READYZ_PATH = "/readyz"
HOOKS_PATH = ".githooks"
TOOLS = ("uv", "docker", "git")
# A key `.env.example` leaves at its default, written `# KEY=`: `.env` may set it or not.
OPTIONAL_KEY = re.compile(r"^# ([A-Z][A-Z0-9_]*)=")


@dataclass(frozen=True)
class Outcome:
    """What one check found."""

    status: Status
    detail: str


@dataclass(frozen=True)
class Check:
    """One named check and the probe that runs it."""

    name: str
    probe: Callable[[], Outcome]


@dataclass(frozen=True)
class EnvDiff:
    """The keys `.env` lacks and the keys it has that `.env.example` does not document."""

    missing: tuple[str, ...]
    extra: tuple[str, ...]


def env_keys(text: str) -> set[str]:
    """The keys of a dotenv file, ignoring blank lines and comments."""
    keys: set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            keys.add(stripped.split("=", 1)[0].strip())
    return keys


def optional_keys(example: str) -> set[str]:
    """The keys `.env.example` writes as `# KEY=`, which `.env` may set by taking the `# ` off."""
    return {match[1] for line in example.splitlines() if (match := OPTIONAL_KEY.match(line))}


def compare_env(example: str, env: str) -> EnvDiff:
    """Compares the keys of `.env.example` and `.env`; values are never read or shown."""
    wanted, present = env_keys(example), env_keys(env)
    extra = present - wanted - optional_keys(example)
    return EnvDiff(missing=tuple(sorted(wanted - present)), extra=tuple(sorted(extra)))


type Runner = Callable[[Sequence[str], Path], subprocess.CompletedProcess[str] | None]


def run_command(
    argv: Sequence[str], cwd: Path, timeout_s: float = COMMAND_TIMEOUT_S
) -> subprocess.CompletedProcess[str] | None:
    """Runs a command; None when it is not installed or does not answer in time."""
    path = shutil.which(argv[0])
    if path is None:
        return None
    try:
        return subprocess.run(
            [path, *argv[1:]],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None


def tool_probe(name: str) -> Outcome:
    """A tool is on PATH."""
    path = shutil.which(name)
    return Outcome("ok", path) if path else Outcome("fail", f"install {name}")


def docker_probe(cwd: Path, run: Runner = run_command) -> Outcome:
    """The Docker daemon answers."""
    done = run(["docker", "info"], cwd)
    if done is None or done.returncode != 0:
        return Outcome("fail", "start Docker")
    return Outcome("ok", "the daemon answers")


def hooks_probe(cwd: Path, run: Runner = run_command) -> Outcome:
    """git runs the hooks in .githooks."""
    done = run(["git", "config", "--get", "core.hooksPath"], cwd)
    if done is not None and done.stdout.strip() == HOOKS_PATH:
        return Outcome("ok", f"core.hooksPath is {HOOKS_PATH}")
    return Outcome("fail", "run `make setup` to install the git hooks")


def env_probe(example: Path, env: Path) -> Outcome:
    """`.env` has exactly the keys `.env.example` documents."""
    if not example.is_file():
        return Outcome("skipped", f"there is no {example.name} yet")
    if not env.is_file():
        return Outcome("fail", f"there is no {env.name}; run `make setup`")
    diff = compare_env(example.read_text(encoding="utf-8"), env.read_text(encoding="utf-8"))
    problems = [f"missing {key}" for key in diff.missing] + [f"stale {key}" for key in diff.extra]
    if problems:
        return Outcome("fail", f"{', '.join(problems)}; edit {env.name} to match {example.name}")
    return Outcome("ok", f"in step with {example.name}")


def compose_api_port(cwd: Path, run: Runner = run_command) -> int | None:
    """The host port the Compose stack's `api` service is published on; None when it is down.

    Compose answers `0.0.0.0:8000`, or another port when `API_HOST_PORT` moved it.
    """
    done = run(["docker", "compose", "port", "api", str(API_CONTAINER_PORT)], cwd)
    if done is None or done.returncode != 0:
        return None
    port = done.stdout.strip().rpartition(":")[2]
    return int(port) if port.isdigit() else None


def http_status(host: str, port: int, path: str) -> int | None:
    """The status code a GET returns, or None when nothing answers."""
    connection = http.client.HTTPConnection(host, port, timeout=COMMAND_TIMEOUT_S)
    try:
        connection.request("GET", path)
        return connection.getresponse().status
    except OSError:
        return None
    finally:
        connection.close()


def api_probe(
    api_port: Callable[[], int | None], fetch: Callable[[str, int, str], int | None]
) -> Outcome:
    """The API reports itself ready, when the stack is up."""
    port = api_port()
    if port is None:
        return Outcome("skipped", "the stack is not running (`make up`)")
    status = fetch(API_HOST, port, READYZ_PATH)
    url = f"http://{API_HOST}:{port}{READYZ_PATH}"
    if status is None:
        return Outcome("fail", f"nothing answers at {url}; see `make logs`")
    if status == 200:
        return Outcome("ok", f"{url} answers 200")
    return Outcome("fail", f"{url} answers {status}; see `make logs`")


def default_checks(root: Path) -> list[Check]:
    """The checks `make doctor` runs in a checkout."""
    return [
        *(Check(f"{name} on PATH", lambda name=name: tool_probe(name)) for name in TOOLS),
        Check("Docker daemon", lambda: docker_probe(root)),
        Check("git hooks", lambda: hooks_probe(root)),
        Check(".env", lambda: env_probe(root / ".env.example", root / ".env")),
        Check("API ready", lambda: api_probe(lambda: compose_api_port(root), http_status)),
    ]


def run_checks(checks: Sequence[Check], out: TextIO) -> int:
    """Runs every check, prints one line each, and returns 1 when any failed."""
    failed = False
    for check in checks:
        outcome = check.probe()
        out.write(f"{outcome.status:<8} {check.name}: {outcome.detail}\n")
        failed = failed or outcome.status == "fail"
    return 1 if failed else 0


def main() -> int:
    """Checks the checkout in the current directory."""
    return run_checks(default_checks(Path.cwd()), sys.stdout)


if __name__ == "__main__":
    raise SystemExit(main())
