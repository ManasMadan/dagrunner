"""The platform the apps share, built by `build_platform` on a test's own database and vhost.

Tests and processes are wired by the same code; only the settings and the clock differ.
"""

from collections.abc import Generator
from contextlib import contextmanager

from pydantic import SecretStr

from apps.platform import Platform, build_platform
from core.broker.declare_topology import declare_topology
from core.broker.rabbit_client import RabbitClient
from core.config.settings import Settings
from tests.support.fakes import FakeClock
from tests.support.registration import POOLS, WORKFLOWS, register_samples

DELIVERY_LIMIT = 5
CONSUMER_TIMEOUT_S = 1800.0
SAMPLE_MANAGERS = "tests.support.managers"


def settings_for(db_url: str, rabbit_url: str) -> Settings:
    """Settings for the test's database and vhost, with the sample workflows and no faults."""
    return Settings(
        database_url=SecretStr(db_url),
        rabbitmq_url=SecretStr(rabbit_url),
        managers_package=SAMPLE_MANAGERS,
        workflows_dir=WORKFLOWS,
        delivery_limit=DELIVERY_LIMIT,
        consumer_timeout_s=CONSUMER_TIMEOUT_S,
        faults="",
        health_file=None,
    )


@contextmanager
def start_platform(db_url: str, clock: FakeClock, rabbit_url: str) -> Generator[Platform]:
    """Build the platform, register the samples and declare every sample pool's queue."""
    platform = build_platform(settings_for(db_url, rabbit_url), clock)
    try:
        register_samples(platform.uow_factory, clock)
        client = RabbitClient(rabbit_url)
        try:
            declare_topology(client, POOLS, DELIVERY_LIMIT, CONSUMER_TIMEOUT_S)
        finally:
            client.close()
        yield platform
    finally:
        platform.close()


def fake_clock(platform: Platform) -> FakeClock:
    """The platform's clock, which in a test is always the fake one the fixture gave it."""
    assert isinstance(platform.clock, FakeClock)
    return platform.clock
