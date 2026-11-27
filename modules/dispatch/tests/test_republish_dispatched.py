"""Publishing again runs left `dispatched` with no message, against real Postgres and RabbitMQ."""

from collections.abc import Callable, Iterator

import pytest
from structlog.testing import capture_logs

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.broker import PublishFailed, RunMessage
from core.broker.declare_topology import declare_topology
from core.broker.rabbit_client import RabbitClient
from core.broker.rabbit_consumer import RabbitConsumer
from core.broker.rabbit_producer import RabbitProducer
from modules.dispatch import PoolRouter
from modules.dispatch.services.republish_dispatched_service import RepublishDispatched
from modules.runs.runs_module import build_transitioner
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

pytestmark = pytest.mark.integration

type Factory = Callable[[], PostgresUnitOfWork]

POOLS = ("1c0.5m", "2c2m")
QUEUE = "runs.1c0.5m"
REPUBLISH_AFTER_S = 30.0


@pytest.fixture
def producer(rabbit_url: str) -> Iterator[RabbitProducer]:
    """A producer on a fresh vhost with both pools' queues declared."""
    client = RabbitClient(rabbit_url)
    declare_topology(client, POOLS, 5, 1800.0)
    yield RabbitProducer(client)
    client.close()


def test_republish_needs_an_empty_queue_and_a_run_waiting_30_seconds(
    uow_factory: Factory, clock: FakeClock, producer: RabbitProducer, rabbit_url: str
) -> None:
    """A run dispatched over 30 s ago is published again, once, only while its queue is empty."""
    register_samples(uow_factory, clock)
    runs = RunStates(uow_factory, build_transitioner(clock), clock)
    run = runs.dispatched()
    republish = RepublishDispatched(
        uow_factory, clock, producer, PoolRouter(), POOLS, REPUBLISH_AFTER_S
    )
    clock.advance(29)
    assert (republish.execute(), producer.depth(QUEUE)) == (0, 0)
    clock.advance(2)
    assert (republish.execute(), producer.depth(QUEUE)) == (1, 1)
    # Its message now waits on the queue, so nothing is published again.
    assert (republish.execute(), producer.depth(QUEUE)) == (0, 1)
    consumer = RabbitConsumer(RabbitClient(rabbit_url), QUEUE)
    delivery = consumer.receive(5.0)
    assert delivery is not None
    assert delivery.message == RunMessage(run.id)
    consumer.close()


class FailsOnce:
    """The real producer, except that its first publish is refused as the broker might."""

    def __init__(self, producer: RabbitProducer) -> None:
        """Wrap `producer`."""
        self._producer = producer
        self._failed = False

    def publish(self, queue: str, message: RunMessage, traceparent: str | None = None) -> None:
        """Refuse the first message; publish every later one for real."""
        if not self._failed:
            self._failed = True
            raise PublishFailed(f"publishing to {queue!r} failed")
        self._producer.publish(queue, message, traceparent)

    def depth(self, queue: str) -> int:
        """Ask the real broker."""
        return self._producer.depth(queue)


def test_a_failed_publish_or_depth_is_logged_and_the_rest_go_on(
    uow_factory: Factory, clock: FakeClock, producer: RabbitProducer
) -> None:
    """A pool whose queue cannot be read is passed over, and a refused publish skips one run."""
    register_samples(uow_factory, clock)
    runs = RunStates(uow_factory, build_transitioner(clock), clock)
    first = runs.dispatched()
    clock.advance(1)
    runs.dispatched()
    # `3c3m` has no queue declared, so asking its depth fails on the real broker.
    republish = RepublishDispatched(
        uow_factory, clock, FailsOnce(producer), PoolRouter(), ("3c3m", *POOLS), REPUBLISH_AFTER_S
    )
    clock.advance(31)
    with capture_logs() as logs:
        assert republish.execute() == 1
    assert producer.depth(QUEUE) == 1
    assert [(e["event"], e.get("pool"), e.get("run_id")) for e in logs] == [
        ("queue_depth_failed", "3c3m", None),
        ("republish_failed", "1c0.5m", str(first.id)),
    ]
