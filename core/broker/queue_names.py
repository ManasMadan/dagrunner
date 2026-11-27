"""The queue names: one per pool, and the dead-letter queue."""

from core.broker.errors.base_error import BrokerError

QUEUE_PREFIX = "runs."
DEAD_QUEUE = f"{QUEUE_PREFIX}dead"


def queue_for_pool(pool: str) -> str:
    """Return the queue a pool's workers consume: `runs.<pool>`.

    A pool named `dead` is refused, because its queue would be the dead-letter queue.
    """
    queue = f"{QUEUE_PREFIX}{pool}"
    if queue == DEAD_QUEUE:
        raise BrokerError(f"a pool cannot be named {pool!r}: its queue would be {DEAD_QUEUE!r}")
    return queue
