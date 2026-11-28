"""The scheduler job that drains the dead-letter queue."""

import contextlib
from collections.abc import Callable

from core.broker import BrokerError, DeadLetter, DeadLetterConsumer
from core.logging import setup_logger
from core.types import RunId
from modules.runs import RunsUnitOfWorkFactory

logger = setup_logger(__name__)


class DeadLetterJob:
    """Every 5 s, takes each message off `runs.dead`: logs it, counts it and acks it.

    A message lands there after crashing workers past the delivery limit, or when its body
    was never a run message. The database decides what happens to the run, so this job does
    not touch it: it logs the state the run is in. A run still `dispatched` is published again
    by the republish job once it has waited `republish_after_s`, and any other state means the
    run has moved on without the message.

    The consumer is opened on the first run and dropped after any failure, closing it so a
    message held but not acked goes back on the queue; the next run opens a fresh one. A
    broker that comes back is therefore picked up again without restarting the scheduler.
    """

    def __init__(
        self,
        connect: Callable[[], DeadLetterConsumer],
        uow_factory: RunsUnitOfWorkFactory,
        count: Callable[[], object],
        interval_s: float = 5.0,
        batch: int = 100,
        receive_timeout_s: float = 0.1,
    ) -> None:
        """Keep how to open the consumer, the transaction source, the counter and the limits.

        `batch` caps one run, and `receive_timeout_s` is how long one empty wait holds up the
        scheduler's loop.
        """
        self.name = "dead_letters"
        self.interval_s = interval_s
        self._connect = connect
        self._uow_factory = uow_factory
        self._count = count
        self._batch = batch
        self._receive_timeout_s = receive_timeout_s
        self._consumer: DeadLetterConsumer | None = None

    def run(self) -> None:
        """Settle up to `batch` dead letters, stopping early when the queue is empty."""
        consumer = self._consumer or self._connect()
        self._consumer = consumer
        try:
            for _ in range(self._batch):
                letter = consumer.receive(self._receive_timeout_s)
                if letter is None:
                    return
                self._settle(consumer, letter)
        except Exception:
            self._consumer = None
            with contextlib.suppress(BrokerError):
                consumer.close()
            raise

    def _settle(self, consumer: DeadLetterConsumer, letter: DeadLetter) -> None:
        """Log the dead letter with its run's state, count it, then ack it."""
        logger.warning(
            "run_dead_lettered",
            run_id=None if letter.run_id is None else str(letter.run_id),
            state=self._state_of(letter.run_id),
            queue=letter.queue,
            reason=letter.reason,
        )
        self._count()
        consumer.ack(letter)

    def _state_of(self, run_id: RunId | None) -> str | None:
        """The run's state now, or None for no run ID or a run that is not there."""
        if run_id is None:
            return None
        with self._uow_factory() as uow:
            run = uow.runs.get(run_id)
        return None if run is None else run.state.value
