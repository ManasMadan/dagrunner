"""Queue names: `runs.<pool>` for a pool and `runs.dead` for dead letters."""

import pytest

from core.broker import BrokerError, queue_for_pool


def test_a_pools_queue_is_named_after_it() -> None:
    """A pool's queue is `runs.<pool>`."""
    assert queue_for_pool("2c2m") == "runs.2c2m"


def test_a_pool_named_dead_is_refused() -> None:
    """Its queue would be the dead-letter queue, so its runs would never be consumed."""
    with pytest.raises(BrokerError, match="dead"):
        queue_for_pool("dead")
