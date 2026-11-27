"""Fixtures shared by every test in the repo."""

import shutil
import subprocess
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from urllib.parse import quote

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.rabbitmq import RabbitMqContainer

from tests.support.rabbit import RabbitManagement

RABBIT_IMAGE = "rabbitmq:4.4-management"
MANAGEMENT_PORT = 15672

type Git = Callable[..., str]


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """Start one Postgres for the whole session and return its URL in psycopg form."""
    with PostgresContainer("postgres:18", driver=None) as postgres:
        yield postgres.get_connection_url()


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """An empty git repository with one commit, so the git hooks have something to run in."""
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "--quiet", "--initial-branch=main")
    run_git(repo, "config", "user.email", "tests@example.com")
    run_git(repo, "config", "user.name", "Tests")
    # The developer's global config may sign commits; a throwaway repository never needs to.
    run_git(repo, "config", "commit.gpgsign", "false")
    run_git(repo, "commit", "--quiet", "--allow-empty", "--message", "chore(repo): start")
    return repo


@pytest.fixture
def git(git_repo: Path) -> Git:
    """Runs git in `git_repo` and returns its output."""

    def run(*args: str) -> str:
        return run_git(git_repo, *args)

    return run


def run_git(repo: Path, *args: str) -> str:
    """Runs one git command in `repo`, failing the test if git fails."""
    path = shutil.which("git")
    if path is None:
        raise FileNotFoundError("git is not on PATH")
    done = subprocess.run([path, *args], cwd=repo, capture_output=True, text=True, check=True)
    return done.stdout


@pytest.fixture(scope="session")
def rabbitmq() -> Iterator[RabbitMqContainer]:
    """Start one RabbitMQ, with its management API, for the whole session."""
    with RabbitMqContainer(RABBIT_IMAGE).with_exposed_ports(MANAGEMENT_PORT) as container:
        yield container


@pytest.fixture(scope="session")
def rabbit_management(rabbitmq: RabbitMqContainer) -> RabbitManagement:
    """Return a client for the session broker's management API."""
    return RabbitManagement(
        rabbitmq.get_container_host_ip(),
        int(rabbitmq.get_exposed_port(MANAGEMENT_PORT)),
        rabbitmq.username,
        rabbitmq.password,
    )


@pytest.fixture
def rabbit_url(rabbitmq: RabbitMqContainer, rabbit_management: RabbitManagement) -> Iterator[str]:
    """Create a fresh vhost for one test and return its AMQP URL; the vhost is its name.

    A vhost per test keeps queues and messages apart without starting a broker per test.
    """
    vhost = f"test-{uuid.uuid4().hex}"
    quoted = quote(vhost, safe="")
    rabbit_management.request("PUT", f"/vhosts/{quoted}")
    host = rabbitmq.get_container_host_ip()
    port = rabbitmq.get_exposed_port(rabbitmq.port)
    yield f"amqp://{rabbitmq.username}:{rabbitmq.password}@{host}:{port}/{quoted}"
    rabbit_management.request("DELETE", f"/vhosts/{quoted}")
