"""The operations wired against a test's own database and vhost, with the samples registered.

It holds what the operations built so far need; the platform the apps share replaces it.
"""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.broker.declare_topology import declare_topology
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_producer import RabbitProducer
from modules.dispatch import PoolRouter
from modules.dispatch.dispatch_module import build_admit_runs, build_dispatch_runs
from modules.dispatch.services.admit_runs_service import AdmitRuns
from modules.dispatch.services.dispatch_runs_service import DispatchRuns
from modules.runs import Transitioner
from modules.runs.runs_module import build_transitioner
from tests.support.fakes import FakeClock
from tests.support.registration import POOLS, register_samples

DELIVERY_LIMIT = 5
CONSUMER_TIMEOUT_S = 1800.0


@dataclass(frozen=True)
class Platform:
    """The operations and what they run on, for an integration test to drive."""

    uow_factory: Callable[[], PostgresUnitOfWork]
    clock: FakeClock
    rabbit_url: str
    producer: RabbitProducer
    transitioner: Transitioner
    dispatch: DispatchRuns
    admit: AdmitRuns


@contextmanager
def start_platform(
    uow_factory: Callable[[], PostgresUnitOfWork], clock: FakeClock, rabbit_url: str
) -> Generator[Platform]:
    """Register the samples, declare every sample pool's queue and wire the operations."""
    register_samples(uow_factory, clock)
    client = RabbitClient(rabbit_url)
    declare_topology(client, POOLS, DELIVERY_LIMIT, CONSUMER_TIMEOUT_S)
    producer = RabbitProducer(client)
    transitioner = build_transitioner(clock)
    dispatch = build_dispatch_runs(uow_factory, transitioner, producer, PoolRouter(), clock)
    admit = build_admit_runs(uow_factory, transitioner, dispatch.execute)
    try:
        yield Platform(uow_factory, clock, rabbit_url, producer, transitioner, dispatch, admit)
    finally:
        client.close()
