"""The part of a graph compiled with a checkpointer that the local runner uses."""

from typing import Protocol

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, StateSnapshot

from core.types import JsonObject


class CheckpointedGraph(Protocol):
    """A compiled graph with a checkpointer, with LangGraph's loose types pinned."""

    def invoke(self, input: JsonObject | Command[str], config: RunnableConfig) -> object:
        """Run the graph until it ends or pauses."""
        ...

    def get_state(self, config: RunnableConfig) -> StateSnapshot:
        """Read the latest checkpoint of a thread."""
        ...
