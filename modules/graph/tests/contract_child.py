"""Run a contract graph in its own process, so a test can kill it or watch it exit.

Usage: `python -m modules.graph.tests.contract_child URL FOLDER THREAD_ID MODE`.
MODE `block` runs `killable` until it blocks after its task; `exit_in_last` runs `stepped`
until its last node exits. The test learns how far the graph got from Postgres and from the
files the graph writes into FOLDER.
"""

import sys
from pathlib import Path

from langgraph.checkpoint.postgres import PostgresSaver

from modules.graph.tests.contract_graphs import Graph, Ran, killable, stepped


def main(url: str, folder: str, thread_id: str, mode: str) -> None:
    """Start the graph for `mode` on a fresh thread and let it run as far as `mode` allows.

    Any mode other than `block` or `exit_in_last` is a mistake in the test that started this
    process, so it is rejected before anything connects to Postgres.
    """
    if mode not in {"block", "exit_in_last"}:
        message = f"unknown mode {mode!r}; expected 'block' or 'exit_in_last'"
        raise ValueError(message)
    with PostgresSaver.from_conn_string(url) as saver:
        graph: Graph[Ran] = (
            killable(saver, Path(folder), "block")
            if mode == "block"
            else stepped(saver, Path(folder), "exit_in_last")
        )
        for _ in graph.stream(
            {"ran": []}, {"configurable": {"thread_id": thread_id}}, durability="sync"
        ):
            pass


if __name__ == "__main__":
    main(*sys.argv[1:5])
