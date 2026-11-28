"""One message taken off the dead-letter queue."""

from dataclasses import dataclass

from core.types import RunId


@dataclass(frozen=True, slots=True)
class DeadLetter:
    """A dead-lettered message: the run it names, if it names one, and why RabbitMQ moved it.

    `run_id` is None for a body that was never a run message. `queue` and `reason` are
    RabbitMQ's `x-first-death-queue` and `x-first-death-reason` headers, such as `runs.2c2m`
    and `delivery_limit`.
    """

    tag: int
    run_id: RunId | None
    queue: str | None
    reason: str | None
