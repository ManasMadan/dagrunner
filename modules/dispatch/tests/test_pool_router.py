"""The router maps a pool to the queue its workers consume."""

from modules.dispatch import PoolRouter


def test_pool_router() -> None:
    """A pool's queue is `runs.<pool>`."""
    assert PoolRouter().queue_for("2c2m") == "runs.2c2m"
