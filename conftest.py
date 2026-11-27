"""Fixtures shared by every test in the repo."""

from collections.abc import Iterator

import pytest
from testcontainers.community.postgres import PostgresContainer


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """Start one Postgres for the whole session and return its URL in psycopg form."""
    with PostgresContainer("postgres:18", driver=None) as postgres:
        yield postgres.get_connection_url()
