import pytest

from modules.graph.services.checkpointer import open_checkpointer, setup_checkpoint_tables

pytestmark = pytest.mark.integration


def test_checkpoint_tables_can_be_set_up_twice(postgres_url: str) -> None:
    """Setup is safe to run on every start, and the saver then reads an empty thread."""
    setup_checkpoint_tables(postgres_url)
    setup_checkpoint_tables(postgres_url)
    with open_checkpointer(postgres_url) as saver:
        assert saver.get_tuple({"configurable": {"thread_id": "no-such-run"}}) is None
