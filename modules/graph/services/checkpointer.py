"""LangGraph's Postgres checkpointer, which holds every run's graph state."""

from contextlib import AbstractContextManager

from langgraph.checkpoint.postgres import PostgresSaver


def open_checkpointer(psycopg_url: str) -> AbstractContextManager[PostgresSaver]:
    """Open a saver on its own connection; the connection closes with the block."""
    return PostgresSaver.from_conn_string(psycopg_url)


def setup_checkpoint_tables(psycopg_url: str) -> None:
    """Create or migrate LangGraph's checkpoint tables; safe to run on every start."""
    with open_checkpointer(psycopg_url) as saver:
        saver.setup()
