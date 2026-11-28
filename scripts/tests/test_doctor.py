"""Tests for `make doctor`."""

import io
import subprocess
import sys
import threading
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from conftest import Git
from scripts.doctor import (
    Check,
    EnvDiff,
    Outcome,
    Runner,
    api_probe,
    compare_env,
    compose_api_port,
    docker_probe,
    env_probe,
    hooks_probe,
    http_status,
    run_checks,
    run_command,
    tool_probe,
)

REPO = Path(__file__).resolve().parents[2]


def answering(code: int, stdout: str = "") -> Runner:
    """A command runner that answers every command with one exit code and output."""

    def run(argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(argv), code, stdout, "")

    return run


def not_installed(argv: Sequence[str], cwd: Path) -> None:
    """A command runner for a machine where nothing is installed."""


def test_compare_env() -> None:
    """Keys only: what `.env` lacks and what it has that the example does not."""
    assert compare_env("A=1\nB=2\n", "A=9\nC=3\n") == EnvDiff(missing=("B",), extra=("C",))


def test_compare_env_ignores_comments_blank_lines_and_values() -> None:
    """Comments, blank lines and lines without `=` are not keys."""
    example = "# the database\nA=1\n\n  B = 2\nnot a key\n"
    assert compare_env(example, "A=\nB=x\n") == EnvDiff(missing=(), extra=())


def test_a_key_the_example_leaves_commented_out_may_be_set_or_not() -> None:
    """`# KEY=` in the example documents an optional key: setting it in `.env` is not stale."""
    example = "A=1\n# B=5432\n# a comment = not a key\n"
    assert compare_env(example, "A=\nB=5433\n") == EnvDiff(missing=(), extra=())
    assert compare_env(example, "A=\n") == EnvDiff(missing=(), extra=())


def test_doctor_prints_each_check_and_exits_1_when_one_fails() -> None:
    """Every check gets one line; a failure makes the exit code 1."""
    out = io.StringIO()
    checks = [
        Check("first", lambda: Outcome("ok", "fine")),
        Check("second", lambda: Outcome("fail", "broken")),
        Check("third", lambda: Outcome("skipped", "not yet")),
    ]
    assert run_checks(checks, out) == 1
    assert out.getvalue().splitlines() == [
        "ok       first: fine",
        "fail     second: broken",
        "skipped  third: not yet",
    ]


def test_doctor_exits_0_when_nothing_fails() -> None:
    """Skipped checks do not fail the run."""
    checks = [Check("a", lambda: Outcome("ok", "")), Check("b", lambda: Outcome("skipped", ""))]
    assert run_checks(checks, io.StringIO()) == 0


def test_env_probe(tmp_path: Path) -> None:
    """Skipped without an example, failed without `.env` or with drift, ok when in step."""
    example, env = tmp_path / ".env.example", tmp_path / ".env"
    assert env_probe(example, env).status == "skipped"
    example.write_text("A=1\nB=2\n")
    assert env_probe(example, env) == Outcome("fail", "there is no .env; run `make setup`")
    env.write_text("A=1\nC=3\n")
    assert env_probe(example, env).detail.startswith("missing B, stale C;")
    env.write_text("B=2\nA=secret\n")
    assert env_probe(example, env).status == "ok"


def test_tool_probe() -> None:
    """A tool on PATH is ok; a missing one says to install it."""
    assert tool_probe("git").status == "ok"
    assert tool_probe("no-such-tool-anywhere") == Outcome("fail", "install no-such-tool-anywhere")


def test_docker_probe(tmp_path: Path) -> None:
    """The daemon is up when `docker info` succeeds."""
    assert docker_probe(tmp_path, answering(0)).status == "ok"
    assert docker_probe(tmp_path, answering(1)).status == "fail"
    assert docker_probe(tmp_path, not_installed).status == "fail"


def test_hooks_probe(git_repo: Path, git: Git) -> None:
    """The hooks are installed only when core.hooksPath points at .githooks."""
    assert hooks_probe(git_repo).status == "fail"
    git("config", "core.hooksPath", ".githooks")
    assert hooks_probe(git_repo).status == "ok"


def test_compose_api_port(tmp_path: Path) -> None:
    """The port is whatever Compose published the api on; None while the api is not running."""
    assert compose_api_port(tmp_path, answering(0, "0.0.0.0:8000\n")) == 8000
    assert compose_api_port(tmp_path, answering(0, "0.0.0.0:18000\n")) == 18000
    assert compose_api_port(tmp_path, answering(0, "\n")) is None
    assert compose_api_port(tmp_path, answering(1, 'service "api" is not running\n')) is None
    assert compose_api_port(tmp_path, not_installed) is None


def test_api_probe() -> None:
    """Skipped while the stack is down; otherwise /readyz must answer 200 on the api's port."""
    asked: list[int] = []

    def fetch(host: str, port: int, path: str) -> int:
        asked.append(port)
        return 200

    assert api_probe(lambda: None, fetch).status == "skipped"
    assert api_probe(lambda: 18000, fetch) == Outcome(
        "ok", "http://localhost:18000/readyz answers 200"
    )
    assert asked == [18000]
    assert "answers 503" in api_probe(lambda: 8000, lambda host, port, path: 503).detail
    assert "nothing answers" in api_probe(lambda: 8000, lambda host, port, path: None).detail


def test_run_command(tmp_path: Path) -> None:
    """A command that runs gives its result; a missing or hung one gives None."""
    done = run_command(["git", "--version"], tmp_path)
    assert done is not None
    assert done.stdout.startswith("git version")
    assert run_command(["no-such-tool-anywhere"], tmp_path) is None
    assert run_command(["sleep", "5"], tmp_path, timeout_s=0.1) is None


class Answer(BaseHTTPRequestHandler):
    """Answers /readyz with 200 and anything else with 503."""

    def do_GET(self) -> None:
        """Sends the status for the requested path."""
        self.send_response(200 if self.path == "/readyz" else 503)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        """Keeps the test output quiet."""


@pytest.fixture
def server() -> Iterator[int]:
    """A local HTTP server on a free port, for the duration of one test."""
    httpd = HTTPServer(("127.0.0.1", 0), Answer)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    port = httpd.server_address[1]
    httpd.server_close()
    assert http_status("127.0.0.1", port, "/readyz") is None


def test_http_status(server: int) -> None:
    """The real status code comes back; a closed port gives None (checked after shutdown)."""
    assert http_status("127.0.0.1", server, "/readyz") == 200
    assert http_status("127.0.0.1", server, "/other") == 503


def test_main_runs_every_check() -> None:
    """`python -m scripts.doctor` prints a line for each check in this checkout."""
    done = subprocess.run(
        [sys.executable, "-m", "scripts.doctor"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    names = [line.split(":")[0].split(maxsplit=1)[1] for line in done.stdout.splitlines()]
    assert names == [
        "uv on PATH",
        "docker on PATH",
        "git on PATH",
        "Docker daemon",
        "git hooks",
        ".env",
        "API ready",
    ]
