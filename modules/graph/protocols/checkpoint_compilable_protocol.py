"""The part of an uncompiled `StateGraph` that the local runner uses."""

from typing import Protocol

from langgraph.checkpoint.memory import InMemorySaver

from modules.graph.protocols.checkpointed_graph_protocol import CheckpointedGraph


class CheckpointCompilable(Protocol):
    """An uncompiled `StateGraph`, as the local runner compiles it."""

    def compile(self, checkpointer: InMemorySaver) -> CheckpointedGraph:
        """Compile the graph against an in-memory checkpointer."""
        ...
