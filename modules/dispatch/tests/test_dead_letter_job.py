"""Draining the dead-letter queue, against real Postgres and RabbitMQ."""

from collections.abc import Callable, Iterator

import pytest
from structlog.testing import capture_logs

from apps.postgres_unit_of_work import PostgresUnitOfWork
from core.broker import DEAD_QUEUE, BrokerUnavailable, DeadLetter, RunMessage
from core.broker.declare_topology import declare_topology
from core.broker.rabbit_client import Headers, RabbitClient
from core.broker.rabbit_dead_letter_consumer import RabbitDeadLetterConsumer
from core.broker.rabbit_producer import RabbitProducer
from core.broker.run_message_codec import encode
from core.broker.tests.support import settled_depth
from core.types import new_run_id
from modules.dispatch import DeadLetterJob
from modules.runs import RunsUnitOfWork
from modules.runs.runs_module import build_transitioner
from tests.support.fakes import FakeClock
from tests.support.registration import register_samples
from tests.support.run_states import RunStates

type Factory = Callable[[], PostgresUnitOfWork]

QUEUE = "runs.1c0.5m"
RECEIVE_S = 5.0


@pytest.fixture
def producer(rabbit_url: str) -> Iterator[RabbitProducer]:
    """A producer on a fresh vhost with the pool queues and `runs.dead` declared."""
    client = RabbitClient(rabbit_url)
    declare_topology(client, ["1c0.5m"], 5, 1800.0)
    yield RabbitProducer(client)
    client.close()


def dead_letter(rabbit_url: str, body: bytes) -> None:
    """Put `body` on the pool queue and reject it without requeue, as RabbitMQ's limit would."""
    client = RabbitClient(rabbit_url)
    client.publish(QUEUE, body, {})
    tags: list[int] = []

    def keep(tag: int, redelivered: bool, headers: Headers, body: bytes) -> None:
        tags.append(tag)

    client.consume(QUEUE, keep)
    while not tags:
        client.process(RECEIVE_S)
    client.reject(tags[0], requeue=False)
    client.close()


@pytest.mark.integration
def test_each_dead_letter_is_logged_with_its_run_s_state_counted_and_acked(
    uow_factory: Factory, clock: FakeClock, producer: RabbitProducer, rabbit_url: str
) -> None:
    """A run message and a malformed body both come off `runs.dead`, logged and counted."""
    register_samples(uow_factory, clock)
    run = RunStates(uow_factory, build_transitioner(clock), clock).dispatched()
    dead_letter(rabbit_url, encode(RunMessage(run.id)))
    dead_letter(rabbit_url, b"not a run")
    assert settled_depth(producer, DEAD_QUEUE, 2) == 2
    counted: list[str] = []
    job = DeadLetterJob(
        lambda: RabbitDeadLetterConsumer(RabbitClient(rabbit_url)),
        uow_factory,
        lambda: counted.append("dead"),
        receive_timeout_s=RECEIVE_S,
    )
    with capture_logs() as logs:
        while len(counted) < 2:
            job.run()
    assert [
        (log["event"], log["run_id"], log["state"], log["queue"], log["reason"]) for log in logs
    ] == [
        ("run_dead_lettered", str(run.id), "dispatched", QUEUE, "rejected"),
        ("run_dead_lettered", None, None, QUEUE, "rejected"),
    ]
    assert settled_depth(producer, DEAD_QUEUE, 0) == 0
    assert (job.name, job.interval_s) == ("dead_letters", 5.0)


@pytest.mark.integration
def test_a_run_no_longer_in_the_database_is_logged_without_a_state(
    uow_factory: Factory, producer: RabbitProducer, rabbit_url: str
) -> None:
    """A run message naming no stored run is still settled."""
    run_id = new_run_id()
    dead_letter(rabbit_url, encode(RunMessage(run_id)))
    assert settled_depth(producer, DEAD_QUEUE, 1) == 1
    job = DeadLetterJob(
        lambda: RabbitDeadLetterConsumer(RabbitClient(rabbit_url)),
        uow_factory,
        lambda: None,
        receive_timeout_s=RECEIVE_S,
    )
    with capture_logs() as logs:
        job.run()
    assert [(log["run_id"], log["state"]) for log in logs] == [(str(run_id), None)]


def no_database() -> RunsUnitOfWork:
    """A transaction source the test never reaches."""
    raise AssertionError("the job opened a transaction")


class BrokenConsumer:
    """A dead-letter consumer whose connection has gone."""

    def __init__(self) -> None:
        """Start open."""
        self.closed = False

    def receive(self, timeout_s: float) -> DeadLetter | None:
        """Fail as a lost connection does."""
        raise BrokerUnavailable("waiting failed")

    def ack(self, letter: DeadLetter) -> None:
        """Never reached."""

    def close(self) -> None:
        """Fail to close too, as a dead connection may."""
        self.closed = True
        raise BrokerUnavailable("closing failed")


def test_a_lost_connection_is_dropped_and_the_next_run_opens_a_fresh_one() -> None:
    """After a broker error the job reconnects on its next run instead of failing forever."""
    opened: list[BrokenConsumer] = []

    def connect() -> BrokenConsumer:
        opened.append(BrokenConsumer())
        return opened[-1]

    job = DeadLetterJob(connect, no_database, lambda: None)
    for _ in range(2):
        with pytest.raises(BrokerUnavailable):
            job.run()
    assert [consumer.closed for consumer in opened] == [True, True]


class Letters:
    """A dead-letter consumer holding letters that name no run."""

    def __init__(self, count: int) -> None:
        """Hold `count` letters."""
        self.waiting = [DeadLetter(tag, None, QUEUE, "rejected") for tag in range(count)]
        self.acked: list[int] = []

    def receive(self, timeout_s: float) -> DeadLetter | None:
        """Hand over the next letter."""
        return self.waiting.pop(0) if self.waiting else None

    def ack(self, letter: DeadLetter) -> None:
        """Note the ack."""
        self.acked.append(letter.tag)

    def close(self) -> None:
        """Nothing to close."""


def test_one_run_settles_at_most_a_batch_and_keeps_its_consumer() -> None:
    """The rest wait for the next run, which reuses the same consumer."""
    letters = Letters(3)
    opened: list[Letters] = []

    def connect() -> Letters:
        opened.append(letters)
        return letters

    job = DeadLetterJob(connect, no_database, lambda: None, batch=2)
    job.run()
    assert letters.acked == [0, 1]
    job.run()
    assert (letters.acked, len(opened)) == ([0, 1, 2], 1)
