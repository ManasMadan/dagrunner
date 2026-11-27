"""Routes a run to its pool's queue."""

from core.broker import queue_for_pool


class PoolRouter:
    """Routes a run to the queue named after its pool: `runs.<pool>`."""

    def queue_for(self, pool: str) -> str:
        """Return the queue for `pool`."""
        return queue_for_pool(pool)
