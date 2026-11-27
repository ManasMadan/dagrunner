"""Fixtures shared by every test in the repo."""

import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from testcontainers.community.postgres import PostgresContainer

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
