"""Fixtures for the end-to-end tests: one stack per test module, a tenant per test."""

import uuid
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pytest
from psycopg import sql
from testcontainers.community.rabbitmq import RabbitMqContainer

from tests.e2e.harness import Stack
from tests.support.database import admin, with_database
from tests.support.rabbit import RabbitManagement


@pytest.fixture(scope="module")
def module_stack(
    postgres_url: str,
    rabbitmq: RabbitMqContainer,
    rabbit_management: RabbitManagement,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Stack]:
    """Start the stack on an empty database and a fresh vhost, so setup really migrates and
    declares, and tear all of it down after the module."""
    name = f"e2e_{uuid.uuid4().hex}"
    admin(postgres_url, sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    vhost = quote(name, safe="")
    rabbit_management.request("PUT", f"/vhosts/{vhost}")
    host = rabbitmq.get_container_host_ip()
    port = rabbitmq.get_exposed_port(rabbitmq.port)
    rabbit_url = f"amqp://{rabbitmq.username}:{rabbitmq.password}@{host}:{port}/{vhost}"
    workdir: Path = tmp_path_factory.mktemp("e2e")
    stack = Stack(workdir, with_database(postgres_url, name), rabbit_url)
    try:
        stack.start()
        yield stack
    finally:
        stack.close()
        rabbit_management.request("DELETE", f"/vhosts/{vhost}")
        admin(postgres_url, sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def stack(module_stack: Stack, tenant: str) -> Iterator[Stack]:
    """The module's stack with the external service's faults reset. After the test, the
    tenant's unfinished runs are cancelled, while its workers can still stop them, and then
    the workers it started are stopped."""
    module_stack.reset_faults()
    yield module_stack
    try:
        module_stack.cancel_unfinished(tenant)
    finally:
        module_stack.stop_workers()


@pytest.fixture
def tenant() -> str:
    """A tenant ID of the test's own, so no test sees another's runs."""
    return f"t-{uuid.uuid4().hex[:12]}"
