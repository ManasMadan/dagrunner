"""Fixtures shared by every test in the repo."""

import shutil
import subprocess
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import pytest
from alembic import command
from langgraph.checkpoint.postgres import PostgresSaver
from opentelemetry import trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from psycopg import sql
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.rabbitmq import RabbitMqContainer

from apps.platform import Platform
from apps.postgres_unit_of_work import PostgresUnitOfWork, make_uow_factory
from core.database.engine import create_engine_for
from modules.telemetry import Metrics
from modules.telemetry.services.build_metrics import build_metrics
from tests.support.collector import Collector, run_collector
from tests.support.database import admin, alembic_config, database_name, with_database
from tests.support.fakes import FakeClock
from tests.support.platform import start_platform
from tests.support.rabbit import RabbitManagement

RABBIT_IMAGE = "rabbitmq:4.4-management"
MANAGEMENT_PORT = 15672
TEMPLATE = "dagrunner_template"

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


@pytest.fixture(scope="session")
def template_url(postgres_url: str) -> str:
    """Build, once, a database holding our migrated tables and LangGraph's checkpoint tables."""
    admin(postgres_url, sql.SQL("CREATE DATABASE {}").format(sql.Identifier(TEMPLATE)))
    url = with_database(postgres_url, TEMPLATE)
    command.upgrade(alembic_config(url), "head")
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()
    return url


def fresh_database(postgres_url: str, template: str) -> Iterator[str]:
    """Create a database from `template`, yield its URL, then drop it."""
    name = f"test_{uuid.uuid4().hex}"
    admin(
        postgres_url,
        sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
            sql.Identifier(name), sql.Identifier(template)
        ),
    )
    yield with_database(postgres_url, name)
    admin(postgres_url, sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def db_url(postgres_url: str, template_url: str) -> Iterator[str]:
    """Give each test its own database, cloned from the template, and drop it afterwards."""
    yield from fresh_database(postgres_url, database_name(template_url))


@pytest.fixture
def empty_db_url(postgres_url: str) -> Iterator[str]:
    """Give a test a database with no tables at all, and drop it afterwards."""
    yield from fresh_database(postgres_url, "template0")


@pytest.fixture
def uow_factory(db_url: str) -> Iterator[Callable[[], PostgresUnitOfWork]]:
    """Units of work on the test's own database."""
    engine = create_engine_for(db_url)
    yield make_uow_factory(engine)
    engine.dispose()


@pytest.fixture
def clock() -> FakeClock:
    """A clock that only moves when the test moves it."""
    return FakeClock(datetime(2026, 11, 27, 9, 0, tzinfo=UTC))


@pytest.fixture(scope="session")
def span_exporter() -> InMemorySpanExporter:
    """Install, once, a tracer provider that keeps every finished span in memory.

    OpenTelemetry lets a process set its tracer provider only once, so the whole session
    shares this one and `spans` clears it around each test.
    """
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return exporter


@pytest.fixture
def spans(span_exporter: InMemorySpanExporter) -> Iterator[InMemorySpanExporter]:
    """The in-memory span exporter, holding only the spans this test finished."""
    span_exporter.clear()
    yield span_exporter
    span_exporter.clear()


@pytest.fixture
def collector() -> Iterator[Collector]:
    """A stand-in OTLP/HTTP collector on loopback, for a child process to export to."""
    with run_collector() as running:
        yield running


@pytest.fixture
def reader() -> InMemoryMetricReader:
    """An in-memory metric reader, for the `metrics` this test records on."""
    return InMemoryMetricReader()


@pytest.fixture
def metrics(reader: InMemoryMetricReader) -> Metrics:
    """The platform's instruments on a meter provider of this test's own, read by `reader`."""
    return build_metrics(MeterProvider(metric_readers=[reader]))


@pytest.fixture
def platform(db_url: str, clock: FakeClock, rabbit_url: str) -> Iterator[Platform]:
    """The apps' platform on the test's database and vhost, with the sample workflows registered."""
    with start_platform(db_url, clock, rabbit_url) as built:
        yield built
